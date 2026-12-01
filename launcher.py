"""
APK Launcher: перетащи APK на APKLauncher.exe, и приложение запустится
в лёгком Android 8.0 (официальный Android Emulator) с Google Play или без.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile

HOME = os.path.join(os.path.expanduser("~"), ".apk-launcher")
SDK = os.path.join(HOME, "sdk")
AVD_HOME = os.path.join(HOME, "avd")
SETTINGS_FILE = os.path.join(HOME, "settings.json")
API = "android-26"  # Android 8.0
BOOT_TIMEOUT = 600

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

# ---------------------------------------------------------------- настройки

PRESETS = {
    "Эконом":  {"ram": 512,  "cores": 1, "res": "480x800",  "dpi": 160},
    "Баланс":  {"ram": 1024, "cores": 2, "res": "720x1280", "dpi": 240},
    "Мощный":  {"ram": 2048, "cores": 4, "res": "1080x1920", "dpi": 420},
}
RESOLUTIONS = ["480x800", "540x960", "720x1280", "1080x1920"]
GPU_MODES = {
    "Видеокарта (меньше нагрузка на CPU)": "host",
    "Авто": "auto",
    "Программно (если глючит графика)": "swiftshader_indirect",
}
DEFAULTS = {
    "preset": "Эконом", "ram": 512, "cores": 1, "res": "480x800", "dpi": 160,
    "google_play": True, "gpu": "auto", "quickboot": True,
    "low_priority": True, "no_animations": True, "ask_every_time": True,
}


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    os.makedirs(HOME, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def settings_window(s):
    """Окно настроек. Возвращает настройки или None, если нажали «Отмена»."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("APK Launcher: настройки")
    root.resizable(False, False)
    result = {"ok": False}
    pad = {"padx": 10, "pady": 4}

    preset = tk.StringVar(value=s["preset"])
    ram = tk.IntVar(value=s["ram"])
    cores = tk.IntVar(value=s["cores"])
    res = tk.StringVar(value=s["res"])
    play = tk.BooleanVar(value=s["google_play"])
    gpu_label = next((k for k, v in GPU_MODES.items() if v == s["gpu"]), "Авто")
    gpu = tk.StringVar(value=gpu_label)
    quick = tk.BooleanVar(value=s["quickboot"])
    lowprio = tk.BooleanVar(value=s["low_priority"])
    noanim = tk.BooleanVar(value=s["no_animations"])
    ask = tk.BooleanVar(value=s["ask_every_time"])
    warn = tk.StringVar()

    def apply_preset(*_):
        p = PRESETS.get(preset.get())
        if p:
            ram.set(p["ram"]); cores.set(p["cores"]); res.set(p["res"])
        update_warn()

    def update_warn(*_):
        if play.get() and ram.get() < 1024:
            warn.set("⚠ Google Play при 512 МБ работает медленно. Для него лучше 1024 МБ.")
        else:
            warn.set("")

    row = 0
    ttk.Label(root, text="Профиль:").grid(row=row, column=0, sticky="w", **pad)
    cb = ttk.Combobox(root, textvariable=preset, state="readonly",
                      values=list(PRESETS) + ["Свой"], width=28)
    cb.grid(row=row, column=1, sticky="w", **pad)
    cb.bind("<<ComboboxSelected>>", apply_preset)

    row += 1
    ttk.Label(root, text="Оперативка Android (МБ):").grid(row=row, column=0, sticky="w", **pad)
    sp = ttk.Spinbox(root, from_=512, to=8192, increment=256, textvariable=ram, width=10,
                     command=lambda: (preset.set("Свой"), update_warn()))
    sp.grid(row=row, column=1, sticky="w", **pad)

    row += 1
    ttk.Label(root, text="Ядра процессора:").grid(row=row, column=0, sticky="w", **pad)
    ttk.Spinbox(root, from_=1, to=8, textvariable=cores, width=10,
                command=lambda: preset.set("Свой")).grid(row=row, column=1, sticky="w", **pad)

    row += 1
    ttk.Label(root, text="Разрешение экрана:").grid(row=row, column=0, sticky="w", **pad)
    rc = ttk.Combobox(root, textvariable=res, values=RESOLUTIONS, state="readonly", width=12)
    rc.grid(row=row, column=1, sticky="w", **pad)
    rc.bind("<<ComboboxSelected>>", lambda *_: preset.set("Свой"))

    row += 1
    ttk.Label(root, text="Графика:").grid(row=row, column=0, sticky="w", **pad)
    ttk.Combobox(root, textvariable=gpu, values=list(GPU_MODES), state="readonly",
                 width=34).grid(row=row, column=1, sticky="w", **pad)

    for text, var in [
        ("Google Play (магазин приложений)", play),
        ("Быстрый старт (сохранять состояние Android)", quick),
        ("Низкий приоритет: ПК не тормозит", lowprio),
        ("Отключить анимации Android (быстрее)", noanim),
        ("Показывать это окно при каждом запуске", ask),
    ]:
        row += 1
        ttk.Checkbutton(root, text=text, variable=var, command=update_warn).grid(
            row=row, column=0, columnspan=2, sticky="w", **pad)

    row += 1
    ttk.Label(root, textvariable=warn, foreground="#b35c00", wraplength=380).grid(
        row=row, column=0, columnspan=2, sticky="w", **pad)

    def ok():
        result["ok"] = True
        root.destroy()

    row += 1
    bar = ttk.Frame(root)
    bar.grid(row=row, column=0, columnspan=2, pady=10)
    ttk.Button(bar, text="Запустить", command=ok).pack(side="left", padx=6)
    ttk.Button(bar, text="Отмена", command=root.destroy).pack(side="left", padx=6)

    update_warn()
    root.mainloop()
    if not result["ok"]:
        return None

    w, h = res.get().split("x")
    dpi = {"480": 160, "540": 200, "720": 240, "1080": 420}.get(w, 240)
    s.update(preset=preset.get(), ram=max(512, int(ram.get())), cores=max(1, int(cores.get())),
             res=res.get(), dpi=dpi, google_play=play.get(), gpu=GPU_MODES[gpu.get()],
             quickboot=quick.get(), low_priority=lowprio.get(),
             no_animations=noanim.get(), ask_every_time=ask.get())
    save_settings(s)
    return s


# ---------------------------------------------------------------- эмулятор

class LauncherError(Exception):
    pass


def log(msg):
    print(f"[APK Launcher] {msg}", flush=True)


def run(cmd, timeout=120, **kw):
    try:
        return subprocess.run(cmd, env=ENV, text=True, capture_output=True,
                              timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout")


def image_info(s):
    tag = "google_apis_playstore" if s["google_play"] else "default"
    pkg = f"system-images;{API};{tag};x86"
    return tag, pkg, sdk_path("system-images", API, tag, "x86")


def avd_name(s):
    return "LiteAPK_Play" if s["google_play"] else "LiteAPK"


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
        for root, _, files in os.walk(latest):
            for f in files:
                os.chmod(os.path.join(root, f), 0o755)


def setup_sdk(s):
    _, pkg, img_dir = image_info(s)
    if not os.path.exists(SDKMANAGER):
        download_cmdtools()
    if all(os.path.exists(x) for x in (EMULATOR, ADB, img_dir)):
        return
    what = "Android 8.0 с Google Play" if s["google_play"] else "Android 8.0"
    log(f"Скачиваю эмулятор и {what} (~1 ГБ, один раз)...")
    subprocess.run([SDKMANAGER, f"--sdk_root={SDK}", "--licenses"], env=ENV,
                   input="y\n" * 30, text=True, capture_output=True)
    r = subprocess.run([SDKMANAGER, f"--sdk_root={SDK}", "platform-tools", "emulator", pkg],
                       env=ENV)
    if r.returncode != 0 or not os.path.exists(img_dir):
        raise LauncherError("Не удалось скачать Android. Проверь интернет и запусти снова.")


def setup_avd(s):
    tag, pkg, _ = image_info(s)
    name = avd_name(s)
    cfg = os.path.join(AVD_HOME, name + ".avd", "config.ini")
    if not os.path.exists(cfg):
        log("Создаю виртуальное устройство...")
        os.makedirs(AVD_HOME, exist_ok=True)
        cmd = [AVDMANAGER, "create", "avd", "-n", name, "-k", pkg, "--force"]
        if s["google_play"]:
            cmd += ["-d", "pixel"]  # Play Store требует профиль устройства с Play
        r = subprocess.run(cmd, env=ENV, input="no\n", text=True, capture_output=True)
        if not os.path.exists(cfg):
            raise LauncherError("Не удалось создать устройство:\n" + r.stdout + r.stderr)

    w, h = s["res"].split("x")
    overrides = {
        "hw.ramSize": str(s["ram"]), "vm.heapSize": "128" if s["ram"] <= 1024 else "256",
        "hw.cpu.ncore": str(s["cores"]),
        "hw.lcd.width": w, "hw.lcd.height": h, "hw.lcd.density": str(s["dpi"]),
        "hw.audioInput": "no", "hw.audioOutput": "no",
        "hw.camera.back": "none", "hw.camera.front": "none",
        "hw.gps": "no", "hw.sensors.proximity": "no", "hw.sensors.orientation": "no",
        "hw.keyboard": "yes", "hw.gpu.enabled": "yes", "hw.gpu.mode": s["gpu"],
        "disk.dataPartition.size": "4G" if s["google_play"] else "2G",
        "tag.id": tag, "PlayStore.enabled": "true" if s["google_play"] else "false",
        "fastboot.forceColdBoot": "no" if s["quickboot"] else "yes",
    }
    with open(cfg, encoding="utf-8") as f:
        lines = [l for l in f.read().splitlines()
                 if l.split("=", 1)[0].strip() not in overrides]
    lines += [f"{k}={v}" for k, v in overrides.items()]
    with open(cfg, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def boot_completed():
    return run([ADB, "shell", "getprop", "sys.boot_completed"], timeout=10).stdout.strip() == "1"


def lighten_android(s):
    """Снимает лишнюю нагрузку внутри Android."""
    cmds = [["settings", "put", "global", "package_verifier_enable", "0"],
            ["settings", "put", "global", "verifier_verify_adb_installs", "0"],
            ["settings", "put", "system", "screen_off_timeout", "1800000"]]
    if s["no_animations"]:
        cmds += [["settings", "put", "global", k, "0"] for k in
                 ("window_animation_scale", "transition_animation_scale",
                  "animator_duration_scale")]
    for c in cmds:
        run([ADB, "shell"] + c, timeout=15)


def start_emulator(s):
    run([ADB, "start-server"], timeout=30)
    if boot_completed():
        log("Android уже запущен.")
        return
    log(f"Запускаю Android 8.0 (RAM {s['ram']} МБ, ядер {s['cores']}). Первый старт 1-3 минуты...")
    cmd = [EMULATOR, "-avd", avd_name(s), "-memory", str(s["ram"]), "-cores", str(s["cores"]),
           "-gpu", s["gpu"], "-no-boot-anim", "-no-audio"]
    if not s["quickboot"]:
        cmd.append("-no-snapshot")
    flags = 0
    if IS_WIN:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP
        if s["low_priority"]:
            flags |= 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
    elif s["low_priority"] and shutil.which("nice"):
        cmd = ["nice", "-n", "10"] + cmd
    proc = subprocess.Popen(cmd, env=ENV, creationflags=flags,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + BOOT_TIMEOUT
    while time.time() < deadline:
        if proc.poll() is not None:
            hint = ("\nПопробуй в настройках «Графика: Программно»." if s["gpu"] != "swiftshader_indirect" else "")
            raise LauncherError(
                "Эмулятор закрылся при запуске.\n"
                "Включи виртуализацию (VT-x/AMD-V) в BIOS и компонент\n"
                "«Платформа низкоуровневой оболочки Windows»." + hint)
        if boot_completed():
            log("Android загружен.")
            lighten_android(s)
            return
        time.sleep(3)
    raise LauncherError("Android не загрузился за 10 минут.")


def third_party_pkgs():
    out = run([ADB, "shell", "pm", "list", "packages", "-3"], timeout=30).stdout
    return {l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:")}


def package_of(apk):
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
    run([ADB, "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"],
        timeout=30)



# ---------------------------------------------------------------- панель управления

def open_url(url):
    url = url.strip()
    if not url:
        return
    if "://" not in url:
        url = ("https://" + url) if "." in url and " " not in url \
            else "https://www.google.com/search?q=" + urllib.parse.quote(url)
    r = run([ADB, "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", url],
            timeout=20)
    if "Error" in r.stdout + r.stderr:
        raise LauncherError("В Android нет браузера.\nВключи в настройках Google Play: в нём есть Chrome.")


def control_panel(s):
    """Окно с браузером и кнопками. Работает, пока открыто."""
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    root = tk.Tk()
    root.title("APK Launcher")
    root.resizable(False, False)
    root.attributes("-topmost", False)
    status = tk.StringVar(value="Android запущен.")

    def safe(fn):
        def wrap(*a):
            try:
                fn(*a)
            except LauncherError as e:
                messagebox.showerror("APK Launcher", str(e))
            except Exception as e:
                messagebox.showerror("APK Launcher", f"{type(e).__name__}: {e}")
        return wrap

    @safe
    def go(*_):
        open_url(url.get())
        status.set("Открыто в браузере Android.")

    @safe
    def install():
        path = filedialog.askopenfilename(title="Выбери APK", filetypes=[("Android APK", "*.apk")])
        if path:
            status.set("Устанавливаю...")
            root.update()
            install_and_launch(path)
            status.set(f"Установлено: {os.path.basename(path)}")

    @safe
    def play():
        r = run([ADB, "shell", "monkey", "-p", "com.android.vending", "-c",
                 "android.intent.category.LAUNCHER", "1"], timeout=20)
        if "No activities" in r.stdout + r.stderr or r.returncode:
            raise LauncherError("Google Play выключен. Включи его в настройках и перезапусти.")

    def home():
        run([ADB, "shell", "input", "keyevent", "3"], timeout=10)

    def back():
        run([ADB, "shell", "input", "keyevent", "4"], timeout=10)

    def shutdown():
        if messagebox.askyesno("APK Launcher", "Выключить Android?"):
            run([ADB, "emu", "kill"], timeout=20)
            root.destroy()

    frm = ttk.Frame(root, padding=10)
    frm.pack(fill="both")
    ttk.Label(frm, text="Браузер: адрес или запрос").grid(row=0, column=0, columnspan=4, sticky="w")
    url = ttk.Entry(frm, width=44)
    url.grid(row=1, column=0, columnspan=3, sticky="we", pady=4)
    url.insert(0, "google.com")
    url.bind("<Return>", go)
    ttk.Button(frm, text="Открыть", command=go).grid(row=1, column=3, padx=(6, 0))

    btns = [("Установить APK", install), ("Google Play", play), ("Домой", home), ("Назад", back)]
    for i, (text, cmd) in enumerate(btns):
        ttk.Button(frm, text=text, command=cmd).grid(row=2, column=i, sticky="we", pady=6, padx=2)
    ttk.Button(frm, text="Выключить Android", command=shutdown).grid(
        row=3, column=0, columnspan=4, sticky="we")
    ttk.Label(frm, textvariable=status, foreground="#555").grid(
        row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))
    root.mainloop()


# ---------------------------------------------------------------- запуск

def pick_apk():
    for arg in sys.argv[1:]:
        if arg.lower().endswith(".apk") and os.path.isfile(arg):
            return os.path.abspath(arg)
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
        root = tk.Tk()
        root.withdraw()
        if messagebox.askyesno("APK Launcher", "Установить APK?\n\n«Нет»: просто открыть Android."):
            path = filedialog.askopenfilename(title="Выбери APK",
                                              filetypes=[("Android APK", "*.apk")])
            root.destroy()
            return path or ""
        root.destroy()
        return ""
    except Exception:
        path = input("Путь к APK (Enter, чтобы просто открыть Android): ").strip().strip('"')
        return path if os.path.isfile(path) else ""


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
    s = load_settings()
    force = "--settings" in sys.argv
    if s["ask_every_time"] or force or not os.path.exists(SETTINGS_FILE):
        try:
            s = settings_window(s)
        except Exception as e:  # нет графики: работаем с сохранёнными настройками
            log(f"Окно настроек недоступно ({e}), беру сохранённые.")
        if s is None:
            return 0
    apk = pick_apk()
    try:
        os.makedirs(HOME, exist_ok=True)
        setup_sdk(s)
        setup_avd(s)
        start_emulator(s)
        if apk:
            install_and_launch(apk)
        if s["google_play"]:
            log("Google Play в меню Android. При первом входе войди в аккаунт Google.")
        log("Готово. Панель управления открыта.")
        try:
            control_panel(s)
        except LauncherError:
            raise
        except Exception as e:  # нет графики
            log(f"Панель недоступна ({e}). Закрой окно эмулятора, когда закончишь.")
        return 0
    except LauncherError as e:
        show_error(str(e))
    except Exception as e:
        show_error(f"{type(e).__name__}: {e}")
    return 1


if __name__ == "__main__":
    code = main()
    if code and getattr(sys, "frozen", False):
        input("\nНажми Enter, чтобы закрыть...")
    sys.exit(code)
