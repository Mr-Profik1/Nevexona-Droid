# APK Launcher

Перетащи `.apk` на `APKLauncher.exe`, и приложение откроется в лёгком Android 8.0.

- Движок: официальный Android Emulator (QEMU), образ Android 8.0 x86 без Google Play
- Оперативка Android: 512 МБ (меняется в `RAM_MB` в `launcher.py`)
- Диск: ~1 ГБ, всё скачивается при первом запуске в `~/.apk-launcher`

## Скачать EXE
Вкладка **Actions** → последний запуск **Build APKLauncher.exe** → артефакт **APKLauncher-windows**.

## Требования
- Windows 10/11 x64
- Включённая виртуализация (VT-x / AMD-V) в BIOS
- Компонент «Платформа низкоуровневой оболочки Windows» (Windows Hypervisor Platform)

## Ограничения
- APK только под ARM (многие игры) на x86-образе не ставятся
- Приложения, требующие Google Play Services, не работают
- При 512 МБ тяжёлые приложения могут тормозить: поставь `RAM_MB = 768`
