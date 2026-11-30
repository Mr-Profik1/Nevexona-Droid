"""
APK Launcher: перетащи APK на APKLauncher.exe, и приложение запустится
в лёгком Android 8.0 (официальный Android Emulator, лимит RAM 512 МБ).
"""
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

RAM_MB = 512
AVD_NAME = "LiteAPK"
SYS_IMAGE = "system-images;android-26;default;x86"  # Android 8.0 без Google Play
BOOT_TIMEOUT = 600  # секунд на загрузку Android

HOME = os.path.join(os.path.expanduser("~"), ".apk-launcher")
SDK = os.path.join(HOME, "sdk")
AVD_HOME = os.path.join(HOME, "avd")

SYSTEM = platform.system()
IS_WIN = SYSTEM == "Windows"
EXE = ".exe" if IS_WIN else ""
BAT = ".bat" if IS_WIN else ""
CMDTOOLS_URL = {
    "Windows": "https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip",
    "Linux": "https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip",
    "Darwin": "https://dl.google.com/android/repository/commandlinetools-mac-11076708_latest.zip",
}.get(SYSTEM)

ENV = dict(os.environ, ANDROID_SDK_ROOT=SDK, ANDROID_HOME=SDK, ANDROID_AVD_HOME=AVD_HOME)


def sdk_path(*parts):
    return os.path.join(SDK, *parts)


SDKMANAGER = sdk_path("cmdline-tools", "latest", "bin", "sdkmanager" + BAT)
AVDMANAGER = sdk_path("cmdline-tools", "latest", "bin", "avdmanager" + BAT)
EMULATOR = sdk_path("emulator", "emulator" + EXE)
ADB = sdk_path("platform-tools", "adb" + EXE)
IMAGE_DIR = sdk_path("system-images", "android-26", "default", "x86")


class LauncherError(Exception):
    pass


def log(msg):
    print(f"[APK Launcher] {msg}", flush=True)


def run(cmd, timeout=120, **kw):
    """Короткая команда с захватом вывода. Не падает на зависании."""
    try:
        return subprocess.run(cmd, env=ENV, text=True, capture_output=True,
                              timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout")


def download_cmdtools():
    if not CMDTOOLS_URL:
        raise LauncherError(f"Система {SYSTEM} не поддерживается.")
    log("Скачиваю Android command-line tools (один раз, ~150 МБ)...")
    os.makedirs(SDK, exist_ok=True)
    archive = os.path.join(HOME, "cmdtools.zip")
    tmp = sdk_path("tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    urllib.request.urlretrieve(CMDTOOLS_URL, archive)
    with zipfile.ZipFile(archive) as z:
        z.extractall(tmp)
    latest = sdk_path("cmdline-tools", "latest")
    shutil.rmtree(latest, ignore_errors=True)
    os.makedirs(os.path.dirname(latest), exist_ok=True)
    shutil.move(os.path.join(tmp, "cmdline-tools"), latest)
    shutil.rmtree(tmp, ignore_errors=True)
    os.remove(archive)
    if not IS_WIN:
        # zipfile не сохраняет права на запуск
        for root, _, files in os.walk(latest):
            for f in files:
                os.chmod(os.path.join(root, f), 0o755)


def setup_sdk():
    if not os.path.exists(SDKMANAGER):
        download_cmdtools()
    if all(os.path.exists(x) for x in (EMULATOR, ADB, IMAGE_DIR)):
        return
    log("Устанавливаю эмулятор и образ Android 8.0 (~1 ГБ на диске, один раз)...")
    subprocess.run([SDKMANAGER, f"--sdk_root={SDK}", "--licenses"], env=ENV,
                   input="y\n" * 30, text=True, capture_output=True)
    r = subprocess.run([SDKMANAGER, f"--sdk_root={SDK}",
                        "platform-tools", "emulator", SYS_IMAGE], env=ENV)
    if r.returncode != 0 or not os.path.exists(EMULATOR):
        raise LauncherError("Не удалось скачать эмулятор. Проверь интернет и запусти снова.")


def setup_avd():
    avd_dir = os.path.join(AVD_HOME, AVD_NAME + ".avd")
    cfg = os.path.join(avd_dir, "config.ini")
    if not os.path.exists(cfg):
        log("Создаю виртуальное устройство...")
        os.makedirs(AVD_HOME, exist_ok=True)
        r = subprocess.run([AVDMANAGER, "create", "avd", "-n", AVD_NAME, "-k", SYS_IMAGE,
                            "--force"], env=ENV, input="no\n", text=True, capture_output=True)
        if not os.path.exists(cfg):
            raise LauncherError("Не удалось создать устройство:\n" + r.stdout + r.stderr)

    # Перезаписываем ключи, а не дописываем дубли
    overrides = {
        "hw.ramSize": str(RAM_MB), "vm.heapSize": "128",
        "hw.lcd.width": "480", "hw.lcd.height": "800", "hw.lcd.density": "160",
        "hw.audioInput": "no", "hw.audioOutput": "no",
        "hw.camera.back": "none", "hw.camera.front": "none",
        "hw.gps": "no", "hw.sensors.proximity": "no",
        "hw.keyboard": "yes", "hw.gpu.enabled": "yes",
        "hw.gpu.mode": "swiftshader_indirect",
        "disk.dataPartition.size": "2G",
    }
    with open(cfg, encoding="utf-8") as f:
        lines = [l for l in f.read().splitlines()
                 if l.split("=", 1)[0].strip() not in overrides]
    lines += [f"{k}={v}" for k, v in overrides.items()]
    with open(cfg, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def boot_completed():
    return run([ADB, "shell", "getprop", "sys.boot_completed"], timeout=10).stdout.strip() == "1"


def start_emulator():
    run([ADB, "start-server"], timeout=30)
    if boot_completed():
        log("Android уже запущен.")
        return
    log(f"Запускаю Android 8.0 (RAM {RAM_MB} МБ). Первый старт 1-3 минуты...")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if IS_WIN else 0
    proc = subprocess.Popen(
        [EMULATOR, "-avd", AVD_NAME, "-memory", str(RAM_MB), "-cores", "2",
         "-gpu", "swiftshader_indirect", "-no-boot-anim", "-no-audio",
         "-no-snapshot-save"],
        env=ENV, creationflags=flags,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + BOOT_TIMEOUT
    while time.time() < deadline:
        if proc.poll() is not None:
            raise LauncherError(
                "Эмулятор закрылся при запуске.\n"
                "Включи виртуализацию (VT-x/AMD-V) в BIOS и компонент\n"
                "«Платформа низкоуровневой оболочки Windows» (Windows Hypervisor Platform).")
        if boot_completed():
            log("Android загружен.")
            return
        time.sleep(3)
    raise LauncherError("Android не загрузился за 10 минут.")


def third_party_pkgs():
    out = run([ADB, "shell", "pm", "list", "packages", "-3"], timeout=30).stdout
    return {l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:")}


def package_of(apk):
    """Имя пакета из APK через aapt из SDK, если он есть."""
    aapt = shutil.which("aapt")
    bt = sdk_path("build-tools")
    if not aapt and os.path.isdir(bt):
        for v in sorted(os.listdir(bt), reverse=True):
            cand = os.path.join(bt, v, "aapt" + EXE)
            if os.path.exists(cand):
                aapt = cand
                break
    if aapt:
        for line in run([aapt, "dump", "badging", apk]).stdout.splitlines():
            if line.startswith("package:") and "name='" in line:
                return line.split("name='", 1)[1].split("'", 1)[0]
    return None


def install_and_launch(apk):
    before = third_party_pkgs()
    log(f"Устанавливаю {os.path.basename(apk)}...")
    r = run([ADB, "install", "-r", "-g", apk], timeout=300)
    if "Success" not in r.stdout:
        msg = (r.stdout + r.stderr).strip()
        if "NO_MATCHING_ABIS" in msg:
            msg += "\n\nЭтот APK собран только под ARM, а эмулятор x86 его не поддерживает."
        raise LauncherError("Ошибка установки:\n" + msg)
    new = third_party_pkgs() - before
    pkg = next(iter(new)) if len(new) == 1 else package_of(apk)
    if not pkg:
        log("Приложение установлено. Открой его в меню Android.")
        return
    log(f"Запускаю {pkg}")
    run([ADB, "shell", "monkey", "-p", pkg, "-c",
         "android.intent.category.LAUNCHER", "1"], timeout=30)


def pick_apk():
    for arg in sys.argv[1:]:
        if arg.lower().endswith(".apk") and os.path.isfile(arg):
            return os.path.abspath(arg)
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        path = filedialog.askopenfilename(title="Выбери APK",
                                          filetypes=[("Android APK", "*.apk")])
        root.destroy()
        return path or None
    except Exception:
        path = input("Путь к APK: ").strip().strip('"')
        return path if os.path.isfile(path) else None


def show_error(text):
    print("\nОШИБКА: " + text, flush=True)
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("APK Launcher", text)
        root.destroy()
    except Exception:
        pass


def main():
    apk = pick_apk()
    if not apk:
        log("APK не выбран.")
        return 0
    try:
        os.makedirs(HOME, exist_ok=True)
        setup_sdk()
        setup_avd()
        start_emulator()
        install_and_launch(apk)
        log("Готово. Окно эмулятора можно закрыть, когда закончишь.")
        return 0
    except LauncherError as e:
        show_error(str(e))
    except Exception as e:  # неожиданные ошибки тоже показываем, а не молча закрываемся
        show_error(f"{type(e).__name__}: {e}")
    return 1


if __name__ == "__main__":
    code = main()
    if code and getattr(sys, "frozen", False):
        input("\nНажми Enter, чтобы закрыть...")
    sys.exit(code)
