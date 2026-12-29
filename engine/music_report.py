class ProbeError(RuntimeError):
    def __init__(self, code):
        super().__init__(TIPS[code])
        self.code = code


TIPS = {
    "not_seen": "Устройство не найдено. Проверьте питание и Bluetooth, закройте Hue на телефоне.",
    "pair_identity": "Адрес подключённого устройства не подтверждён.",
    "pair_status": "Не удалось получить состояние пары Windows.",
    "unpaired": "Windows не видит сохранённую пару. Проверьте её в параметрах Bluetooth.",
    "identity": "Устройство не подтверждено как Philips Hue.",
    "profile": "Не найдена однозначная читаемая характеристика нужного сервиса.",
    "no_write": "Нет свойства Write у нужной характеристики.",
    "lost": "Связь с лентой прервана.",
}
