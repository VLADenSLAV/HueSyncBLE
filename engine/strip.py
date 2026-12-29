"""Discovery and pairing lookup from HueGATT 2.1.1. Only discovers the target and reads GATT."""

import asyncio
import re

from music_report import ProbeError
from observations import FE0F, NAME_HINT, uuid_text

DEVICE_INFO = uuid_text("180a")
MODEL = uuid_text("2a24")
MAKER = uuid_text("2a29")
HUE_SERVICE = "932c32bd-0000-47a2-835a-a8d455b859dd"
POWER = "932c32bd-0002-47a2-835a-a8d455b859dd"
BRIGHTNESS = "932c32bd-0003-47a2-835a-a8d455b859dd"
XY = "932c32bd-0005-47a2-835a-a8d455b859dd"
TEMP = "932c32bd-0004-47a2-835a-a8d455b859dd"
COMBINED = "932c32bd-0007-47a2-835a-a8d455b859dd"


def address_of(value):
    clean = value.strip().replace("-", ":").upper()
    if not re.fullmatch(r"(?:[A-F0-9]{2}:){5}[A-F0-9]{2}", clean):
        raise ValueError("Проверьте адрес Bluetooth")
    return clean


def candidates(events):
    # Service IDs survive renames. Names are discovery hints only.
    found = {}
    for dev, adv in events:
        try:
            address = address_of(dev.address)
        except (ValueError, AttributeError):
            continue
        name = " ".join((adv.local_name or dev.name or "").split())[:64]
        ids = set()
        for uid in (*adv.service_uuids, *adv.service_data):
            try:
                ids.add(uuid_text(uid))
            except ValueError:
                continue
        if not (ids & {FE0F, HUE_SERVICE} or NAME_HINT.search(name) or address in found):
            continue
        found[address] = (name or found.get(address, ("Philips Hue",))[0], address, adv.rssi)
    return sorted(found.values(), key=lambda row: (-row[2], row[1]))


async def scan():
    from bleak import BleakScanner

    async with asyncio.timeout(16):
        results = await BleakScanner.discover(timeout=5.0, return_adv=True)
    return candidates(results.values())


def address_type(device):
    # Bleak 2.1.1 keeps the raw WinRT advertisement and scan response here.
    # If Windows omits this detail, let it resolve the address type itself.
    for attr in ("adv", "scan"):
        try:
            raw = getattr(device.details, attr, None)
            value = raw.bluetooth_address_type.name.lower()
        except (AttributeError, OSError, NotImplementedError):
            continue
        if value in ("public", "random"):
            return value
    return None


async def locate(scanner_factory, address, seconds, link):
    chosen = address_of(address)
    dev = await scanner_factory.find_device_by_address(chosen, timeout=seconds)
    if not dev:
        raise ProbeError("not_seen")
    if dev.address.upper() != chosen:
        raise ProbeError("pair_identity")
    link["matched"] = chosen
    return dev


async def windows_info(client):
    from winrt.windows.devices.enumeration import DeviceInformation

    # The same currently connected WinRT object used by pinned Bleak 2.1.1.
    # Do not resolve another device by name or use a different address if unavailable.
    requester = client._backend._requester
    if requester is None or requester.bluetooth_address != int(client.address.replace(":", ""), 16):
        raise ProbeError("pair_identity")
    async with asyncio.timeout(8):
        info = await DeviceInformation.create_from_id_async(requester.device_information.id)
    if info is None:
        raise ProbeError("pair_status")
    return info


def single_field(services, service_uuid, characteristic_uuid):
    """Match the actual characteristic object, never use a handle from a prior session."""
    fields = [
        (s, c) for s in services for c in s.characteristics if uuid_text(c.uuid) == characteristic_uuid
    ]
    if len(fields) != 1 or uuid_text(fields[0][0].uuid) != service_uuid:
        raise ProbeError("profile")
    field = fields[0][1]
    if "read" not in field.properties:
        raise ProbeError("profile")
    return field


def connected(client, dropped):
    if dropped.is_set() or not client.is_connected:
        raise ProbeError("lost")


async def fresh_read(client, dropped, field):
    connected(client, dropped)
    async with asyncio.timeout(7):
        raw = await client.read_gatt_char(field, use_cached=False)
    connected(client, dropped)
    return bytes(raw)


async def identify(client, dropped, link, address, need_write=True):
    connected(client, dropped)
    if client.address.upper() != address or link.get("matched") != address:
        raise ProbeError("pair_identity")
    services = list(client.services)
    if sum(uuid_text(s.uuid) == HUE_SERVICE for s in services) != 1:
        raise ProbeError("profile")
    info = await windows_info(client)
    if not info.pairing.is_paired:
        raise ProbeError("unpaired")
    present = {uuid_text(c.uuid) for s in services for c in s.characteristics}
    for key, uid in (("model", MODEL), ("manufacturer", MAKER)):
        link[key] = ""
        if uid in present:
            raw = await fresh_read(client, dropped, single_field(services, DEVICE_INFO, uid))
            link[key] = " ".join(raw.decode("utf8", "replace").rstrip(chr(0)).split())[:64]
    if MAKER in present and not re.match(r"^(?:signify|philips)\b", link["manufacturer"], re.I):
        raise ProbeError("identity")
    fields = {}
    for key, uid in dict(power=POWER, brightness=BRIGHTNESS, xy=XY, temp=TEMP, scene=COMBINED).items():
        if uid not in present:
            continue
        try:
            field = single_field(services, HUE_SERVICE, uid)
        except ProbeError:
            if key == "power":
                raise
            continue
        if not need_write or {"write", "write-without-response"}.intersection(field.properties):
            fields[key] = field
    if "power" not in fields:
        raise ProbeError("no_write")
    connected(client, dropped)
    return fields
