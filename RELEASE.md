# Hue Sync BLE 1.6.0 · Windows x64

**Community preview · English / Русский**

Choose your own Philips Hue Bluetooth bulb or strip. The app checks Windows pairing and the light's GATT controls before enabling features. Each device has its own recovery snapshot. Switching to a different address turns schedules off.

- Choose **EN / RU** to switch languages.
- Use **Settings → Windows** to start in the system tray at sign-in.
- **Exit** offers **Turn light off**, **Leave as is** or **Cancel** when connected. **Stop** still restores the light from before sync.
- Sync brightness to music or your screen. Compatible color lights can follow frequency bands or display one scene color. The level meter and multi-point gradients require a supported gradient strip.
- Set sunrise and sunset actions using a local calculation or optional weather data.

**Install** — Extract **HueSyncBLE-1.6.0.zip** and launch **HueSyncBLE.exe**. Pair the light in Windows, close Hue on the phone and click **Connect light**. This unsigned build uses a fresh settings folder.

**Compatibility** — One paired Hue BLE light at a time. Earlier builds were used with LCX004. The new device profiles have been tested in software only. The meter requires the LCX004 1.163.5 profile and MTU ≥ 47. Zigbee-only lights, WiZ and bridge control are unsupported. Avoid pulsing modes if photosensitive.

![Music sync](docs/screenshots/music-en.png)

![Choose a light with simulated discovery results](docs/screenshots/devices-en.png)

<details>
<summary>Screen sync, lighting, meter, scenes, sun, startup and exit</summary>

![Screen sync](docs/screenshots/screen-en.png)

![Lighting](docs/screenshots/lighting-en.png)

![Level meter](docs/screenshots/meter-en.png)

![Scene library](docs/screenshots/scenes-en.png)

![Sunrise and sunset](docs/screenshots/sun-en.png)

![Startup and device settings](docs/screenshots/settings-en.png)

![Exit with a connected light](docs/screenshots/exit-en.png)

</details>

## Русский

В версии 1.6.0 можно выбрать свою лампу или ленту Philips Hue Bluetooth. Программа проверяет сопряжение в Windows и доступные команды. Состояние света сохраняется отдельно для каждого устройства. При выборе другого адреса расписания отключаются.

- **EN / RU** переключает язык интерфейса.
- В разделе **Настройки → Windows** можно включить автозапуск в трее при входе в систему.
- При выходе с подключённым устройством можно **выключить свет**, **оставить как есть** или **отменить выход**. Обычная кнопка «Остановить» возвращает свет до синхронизации.
- Яркость можно синхронизировать с музыкой или экраном. На цветных лампах доступен оттенок из сцены или реакция на частоты. Многоточечный градиент и индикатор требуют совместимой ленты.
- Для расписания по восходу и закату доступны расчёт на ПК и данные погодных сервисов.

**Установка** — Распакуйте **HueSyncBLE-1.6.0.zip** и запустите **HueSyncBLE.exe**. Выполните сопряжение в Windows, закройте Hue на телефоне и нажмите «Подключить свет». У сборки нет цифровой подписи. Используется отдельная папка настроек.

**Совместимость** — Одно устройство Hue BLE за раз. Ранние сборки работали с LCX004. Новые профили проверены на имитации устройств. Индикатор требует профиль LCX004 1.163.5 и MTU от 47. Устройства только с Zigbee, WiZ и управление через Bridge не поддерживаются. При светочувствительности избегайте пульсаций.

![Индикатор уровня](docs/screenshots/meter-ru.png)

<details>
<summary>Выбор устройства, музыка, экран, освещение, сцены, солнце, автозапуск и выход</summary>

![Поиск устройств с демонстрационными адресами](docs/screenshots/devices-ru.png)

![Светомузыка](docs/screenshots/music-ru.png)

![Синхронизация с экраном](docs/screenshots/screen-ru.png)

![Освещение](docs/screenshots/lighting-ru.png)

![Библиотека сцен](docs/screenshots/scenes-ru.png)

![Восход и закат](docs/screenshots/sun-ru.png)

![Настройки автозапуска и устройства](docs/screenshots/settings-ru.png)

![Выход при подключённом светильнике](docs/screenshots/exit-ru.png)

</details>

Screenshots use sample device names and fictional addresses. The picker shows simulated scan results. Независимый проект, не связанный с Signify. Philips Hue is a trademark of Signify.
