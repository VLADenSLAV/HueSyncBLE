"""Small Windows Core Audio binding. Only active render endpoints and shared loopback.
See mmdeviceapi.h, audioclient.h, propidl.h and ksmedia.h from the Windows SDK.
"""

import ctypes as C
import struct
import sys
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from uuid import UUID

P, U, L, Q = C.c_void_p, C.c_uint32, C.c_int32, C.c_int64
ptr, ref = C.POINTER, C.byref
RENDER, MULTIMEDIA, ACTIVE = 0, 1, 1
SHARED, LOOPBACK = 0, 0x00020000
DISCONTINUITY, SILENT, BAD_TIME = 1, 2, 4
EMPTY = 0x08890001
CTX = 23  # CLSCTX_ALL
NOT_FOUND = 0x80070490


def guid(text):
    return (C.c_ubyte * 16).from_buffer_copy(UUID(text).bytes_le)


ENUM_CLASS = guid("bcde0395-e52f-467c-8e3d-c4579291692e")
ENUM_IID = guid("a95664d2-9614-4f35-a746-de8db63617e6")
CLIENT_IID = guid("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
CAPTURE_IID = guid("c8adbd64-e71e-48a0-a4de-185c395cd317")
FRIENDLY = C.create_string_buffer(
    bytes(guid("a45c254e-df1c-4efd-8020-67d146a850e0")) + struct.pack("<I", 14)
)


class AudioError(Exception):
    def __init__(self, step, code=None):
        self.step = step
        self.code = code & 0xFFFFFFFF if code is not None else None
        super().__init__(step if code is None else f"{step} · HRESULT 0x{self.code:08X}")


@dataclass(frozen=True)
class Output:
    key: str
    name: str
    default: bool


@dataclass(frozen=True)
class Format:
    rate: int
    channels: int
    encoding: str
    bits: int
    valid_bits: int
    mask: int
    block: int

    @property
    def label(self):
        return f"{self.rate} Гц · {self.channels} кан. · {self.encoding} {self.bits} бит"


def parse_format(raw):
    """Parse little-endian WAVEFORMATEX, including valid bits left aligned in a PCM container."""
    if len(raw) < 18:
        raise AudioError("Неполный WAVEFORMATEX")
    tag, ch, rate, avg, block, bits, extra = struct.unpack_from("<HHIIHHH", raw)
    valid, mask = bits, 0
    if tag == 65534:
        if extra < 22 or len(raw) < 40:
            raise AudioError("Неполный WAVEFORMATEXTENSIBLE")
        valid, mask = struct.unpack_from("<HI", raw, 18)
        valid = valid or bits
        sub = UUID(bytes_le=raw[24:40])
        if sub == UUID("00000003-0000-0010-8000-00aa00389b71"):
            tag = 3
        elif sub == UUID("00000001-0000-0010-8000-00aa00389b71"):
            tag = 1
        else:
            raise AudioError("Неизвестный подтип формата Windows")
    if not (8000 <= rate <= 384000 and 1 <= ch <= 32 and block == ch * (bits // 8) and avg == rate * block):
        raise AudioError(f"Некорректный формат выхода · {rate} Гц, {ch} кан., {bits} бит")
    if tag == 3 and bits in (32, 64) and valid == bits:
        kind = "Float"
    elif tag == 1 and bits in (8, 16, 24, 32) and 1 <= valid <= bits:
        kind = "PCM"
    else:
        raise AudioError(f"Формат выхода не поддерживается · тип {tag}, {bits} бит")
    return Format(rate, ch, kind, bits, valid, mask, block)


def check(hr, step):
    if hr < 0:
        raise AudioError(step, hr)
    return hr


def method(obj, slot, ret, *args):
    if not obj:
        raise AudioError("Пустой указатель COM")
    address = C.cast(obj, ptr(ptr(P)))[0][slot]
    return C.WINFUNCTYPE(ret, P, *args)(address)


def call(obj, slot, name, types, *args):
    return check(method(obj, slot, L, *types)(obj, *args), name)


def release(obj):
    if obj:
        method(obj, 2, U)(obj)


def owned(stack, obj, slot, name, types, *args):
    out = P()
    call(obj, slot, name, (*types, ptr(P)), *args, ref(out))
    if not out:
        raise AudioError(name)
    stack.callback(release, out)
    return out


@contextmanager
def com():
    if sys.platform != "win32" or C.sizeof(P) != 8:
        raise AudioError("Нужна 64-разрядная Windows")
    ole = C.WinDLL("ole32")
    for name, restype, argtypes in [
        ("CoInitializeEx", L, (P, U)),
        ("CoUninitialize", None, ()),
        ("CoCreateInstance", L, (P, P, U, P, ptr(P))),
        ("CoTaskMemFree", None, (P,)),
        ("PropVariantClear", L, (P,)),
    ]:
        f = getattr(ole, name)
        f.restype = restype
        f.argtypes = argtypes
    check(ole.CoInitializeEx(None, 0), "CoInitializeEx")
    try:
        enum = P()
        check(
            ole.CoCreateInstance(ref(ENUM_CLASS), None, CTX, ref(ENUM_IID), ref(enum)),
            "MMDeviceEnumerator",
        )
        try:
            yield ole, enum
        finally:
            release(enum)
    finally:
        ole.CoUninitialize()


def endpoint_id(ole, dev):
    value = P()
    call(dev, 5, "GetId", (ptr(P),), ref(value))
    if not value:
        raise AudioError("Выход без идентификатора")
    try:
        return C.wstring_at(value)
    finally:
        ole.CoTaskMemFree(value)


def friendly(ole, dev):
    with ExitStack() as stack:
        store = owned(stack, dev, 4, "OpenPropertyStore", (U,), 0)
        var = (C.c_uint64 * 3)()  # 24-byte PROPVARIANT on x64
        try:
            call(store, 5, "FriendlyName", (P, P), ref(FRIENDLY), ref(var))
            if var[0] & 65535 == 31 and var[1]:  # VT_LPWSTR
                text = C.wstring_at(var[1])
                return "".join(t if t.isprintable() else " " for t in text).strip()[:240]
        finally:
            ole.PropVariantClear(ref(var))
    return ""


def renderers(stack, enum):
    devices = owned(stack, enum, 3, "EnumAudioEndpoints", (U, U), RENDER, ACTIVE)
    count = U()
    call(devices, 3, "GetCount", (ptr(U),), ref(count))
    for i in range(count.value):
        yield owned(stack, devices, 4, "Item", (U,), i)


def discover():
    with com() as (ole, enum), ExitStack() as stack:
        default = None
        try:
            default = endpoint_id(
                ole, owned(stack, enum, 4, "GetDefaultAudioEndpoint", (U, U), RENDER, MULTIMEDIA)
            )
        except AudioError:
            pass  # Manual selection remains possible.
        outputs = []
        for i, dev in enumerate(renderers(stack, enum), 1):
            try:
                key = endpoint_id(ole, dev)
            except AudioError:
                continue
            try:
                name = friendly(ole, dev)
            except AudioError:
                name = ""
            outputs.append(Output(key, name or f"Устройство воспроизведения {i}", key == default))
        return outputs


class Stream:
    def __init__(self, client, capture, fmt):
        self.fmt = fmt
        self.capture = capture
        self.packet_size = method(capture, 5, L, ptr(U))
        self.buffer = method(capture, 3, L, ptr(P), ptr(U), ptr(U), ptr(C.c_uint64), ptr(C.c_uint64))
        self.done = method(capture, 4, L, U)
        # Compare the native QPC clock with the 100 ns units reported by WASAPI.
        # Python's performance clock continues to drive the scheduling independently.
        kernel = C.WinDLL("kernel32")
        self.counter = kernel.QueryPerformanceCounter
        self.counter.argtypes = (ptr(Q),)
        self.counter.restype = L
        freq = kernel.QueryPerformanceFrequency
        freq.argtypes = (ptr(Q),)
        freq.restype = L
        self.freq = Q()
        if not freq(ref(self.freq)) or self.freq.value <= 0:
            raise AudioError("QueryPerformanceFrequency")
        frames = U()
        call(client, 4, "GetBufferSize", (ptr(U),), ref(frames))
        self.capacity = frames.value
        self.info = {
            "qpc_frequency": self.freq.value,
            "buffer_ms": round(1000 * self.capacity / fmt.rate, 3),
        }
        for name, slot in [("engine_period_ms", 9), ("stream_latency_ms", 5)]:
            v = Q()
            try:
                if slot == 9:
                    call(client, 9, "GetDevicePeriod", (ptr(Q), P), ref(v), None)
                else:
                    call(client, 5, "GetStreamLatency", (ptr(Q),), ref(v))
                self.info[name] = round(v.value / 10000, 3)
            except AudioError:
                self.info[name] = None

    def poll(self):
        n = U()
        check(self.packet_size(self.capture, ref(n)), "GetNextPacketSize")
        if not n.value:
            return None
        address, flags, stamp = P(), U(), C.c_uint64()
        position, counter = C.c_uint64(), Q()
        hr = check(
            self.buffer(self.capture, ref(address), ref(n), ref(flags), ref(position), ref(stamp)),
            "GetBuffer",
        )
        if hr == EMPTY:
            return None
        try:
            taken = time.perf_counter_ns()
            native_ns = (
                counter.value * 1_000_000_000 // self.freq.value if self.counter(ref(counter)) else None
            )
            if not 0 < n.value <= self.capacity:
                raise AudioError("Некорректная длина аудиопакета")
            if flags.value & SILENT:
                payload = None
            elif not address:
                raise AudioError("Пустой аудиобуфер")
            else:
                payload = C.string_at(address, n.value * self.fmt.block)
            return taken, n.value, flags.value, stamp.value, payload, native_ns, position.value
        finally:
            check(self.done(self.capture, n.value), "ReleaseBuffer")


@contextmanager
def loopback(key):
    """Revalidate the selected render endpoint. Never open a capture endpoint or change mixer settings."""
    with com() as (ole, enum), ExitStack() as stack:
        dev = next((d for d in renderers(stack, enum) if endpoint_id(ole, d) == key), None)
        if dev is None:
            raise AudioError("Выбранный выход больше не активен", NOT_FOUND)
        client = owned(stack, dev, 3, "Activate IAudioClient", (P, U, P), ref(CLIENT_IID), CTX, None)
        wf = P()
        call(client, 8, "GetMixFormat", (ptr(P),), ref(wf))
        if not wf:
            raise AudioError("Пустой формат микшера")
        stack.callback(ole.CoTaskMemFree, wf)
        head = C.string_at(wf, 18)
        fmt = parse_format(
            C.string_at(wf, 40)
            if head[:2] == b"\xfe\xff" and int.from_bytes(head[16:18], "little") >= 22
            else head
        )
        call(client, 3, "Initialize loopback", (U, U, Q, Q, P, P), SHARED, LOOPBACK, 1000000, 0, wf, None)
        capture = owned(stack, client, 14, "GetService IAudioCaptureClient", (P,), ref(CAPTURE_IID))
        stream = Stream(client, capture, fmt)
        call(client, 10, "Start", ())
        try:
            yield stream
        finally:
            call(client, 11, "Stop", ())


# endpointvolume.h, IAudioMeterInformation::GetPeakValue. This interface is
# read-only and has no controls for the master volume or the mute switch.
METER_IID = guid("c02216f6-8c67-4b5b-9d00-d008e73e0064")


@contextmanager
def peak_meter(key):
    """Read the selected render endpoint's normalized peak on the opening thread."""
    with com() as (ole, enum), ExitStack() as stack:
        device = next((d for d in renderers(stack, enum) if endpoint_id(ole, d) == key), None)
        if device is None:
            raise AudioError("Выбранный выход больше не активен", NOT_FOUND)
        obj = owned(
            stack, device, 3, "Activate IAudioMeterInformation", (P, U, P), ref(METER_IID), CTX, None
        )
        get_peak = method(obj, 3, L, ptr(C.c_float))

        def read():
            value = C.c_float()
            check(get_peak(obj, ref(value)), "GetPeakValue")
            if not 0 <= value.value <= 1:
                raise AudioError("Некорректный уровень системного индикатора")
            return value.value

        yield read
