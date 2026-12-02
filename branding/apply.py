#!/usr/bin/env python3
"""Ребрендинг Telegram-iOS -> WipoGram. Запускается из корня репозитория (на macOS: нужен sips)."""
import json, os, re, shutil, subprocess, sys

APP_NAME = "WipoGram"
SERVER_IP = os.environ.get("WIPO_SERVER_IP", "2.26.81.136")
ROOT = os.getcwd()
HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "AppIcon.png")
TG = os.path.join(ROOT, "Telegram")
IOS = os.path.join(TG, "Telegram-iOS")


def patch_name():
    # Имя под иконкой (CFBundleDisplayName) и CFBundleName главного приложения
    path = os.path.join(TG, "BUILD")
    s = open(path).read()
    s2 = re.sub(r"(<key>CFBundleDisplayName</key>\s*<string>)(?:Telegram|Teamgram)(</string>)", r"\g<1>%s\2" % APP_NAME, s)
    s2 = re.sub(r"(<key>CFBundleName</key>\s*<string>)(?:Telegram|Teamgram)(</string>)", r"\g<1>%s\2" % APP_NAME, s2)
    n = s2.count(APP_NAME) - s.count(APP_NAME)
    open(path, "w").write(s2)
    print(f"BUILD: заменено {n} вхождений имени")
    # Локализованные имена (ar, ko и т.п.)
    for d in os.listdir(IOS):
        p = os.path.join(IOS, d, "InfoPlist.strings")
        if d.endswith(".lproj") and os.path.exists(p):
            raw = open(p, "rb").read()
            enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
            t = raw.decode(enc)
            t2 = re.sub(r'("?CFBundle(?:Display)?Name"?\s*=\s*)"[^"]*"', r'\1"%s"' % APP_NAME, t)
            if t2 != t:
                open(p, "wb").write(t2.encode(enc))
                print("локализация:", d)


def patch_main_icon():
    # Главная иконка собирается из Icon Composer (.icon). Заменяем на один слой с нашей картинкой.
    icon_dir = os.path.join(IOS, "Telegram.icon")
    shutil.rmtree(icon_dir)
    os.makedirs(os.path.join(icon_dir, "Assets"))
    shutil.copy(ICON, os.path.join(icon_dir, "Assets", "AppIcon.png"))
    spec = {
        "fill": {"solid": "srgb:0.00000,0.00000,0.00000,1.00000"},
        "groups": [{
            "layers": [{"image-name": "AppIcon.png", "name": "AppIcon", "glass": False}],
            "shadow": {"kind": "neutral", "opacity": 0},
            "translucency": {"enabled": False, "value": 0},
        }],
        "supported-platforms": {"circles": ["watchOS"], "squares": "shared"},
    }
    json.dump(spec, open(os.path.join(icon_dir, "icon.json"), "w"), indent=2)
    print("главная иконка заменена")


def size_of(png):
    out = subprocess.check_output(["sips", "-g", "pixelWidth", "-g", "pixelHeight", png], text=True)
    w = int(re.search(r"pixelWidth: (\d+)", out).group(1))
    h = int(re.search(r"pixelHeight: (\d+)", out).group(1))
    return w, h


def patch_png_icons():
    # Все PNG-иконки (альтернативные иконки, appiconset'ы, IconDefault-*) -> наша картинка того же размера
    targets = []
    for d in os.listdir(IOS):
        full = os.path.join(IOS, d)
        if d.endswith(".alticon") or d in ("AppIcons.xcassets", "DefaultAppIcon.xcassets"):
            for r, _, fs in os.walk(full):
                targets += [os.path.join(r, f) for f in fs if f.endswith(".png")]
        elif d.startswith("IconDefault") and d.endswith(".png"):
            targets.append(full)
    for t in targets:
        w, h = size_of(t)
        subprocess.check_call(["sips", "-s", "format", "png", "-z", str(h), str(w), ICON, "--out", t],
                              stdout=subprocess.DEVNULL)
    print(f"заменено PNG-иконок: {len(targets)}")


def patch_server():
    # Адрес сервера Teamgram в клиенте (порт 10443 уже прописан в форке)
    path = os.path.join(ROOT, "submodules", "TelegramCore", "Sources", "Network", "Network.swift")
    s = open(path).read()
    ips = set(re.findall(r'^\s*1: \["(\d+\.\d+\.\d+\.\d+)"\]', s, re.M))
    for ip in ips:
        s = s.replace('"%s"' % ip, '"%s"' % SERVER_IP)
    open(path, "w").write(s)
    print("сервер:", ", ".join(sorted(ips)) or "?", "->", SERVER_IP)
    if not ips:
        sys.exit("Не нашёл адрес сервера в Network.swift")


def patch_td():
    # TDLib собирается CMake'ом; в скрипте задан только C-компилятор под iOS,
    # а C++ берётся системный под архитектуру машины -> на Intel-Mac ломается проверка atomics.
    # Явно задаём clang++ и arm64 для C++ тоже (на arm64-Mac ничего не меняет).
    path = os.path.join(ROOT, "third-party", "td", "build-td-bazel.sh")
    if not os.path.exists(path):
        return
    s = open(path).read()
    if "CMAKE_CXX_COMPILER" in s:
        return
    cc_line = 'echo "set(CMAKE_C_COMPILER $(xcode-select -p)/Toolchains/XcodeDefault.xctoolchain/usr/bin/clang)" >> toolchain.cmake'
    if cc_line not in s:
        print("TDLib: строка компилятора не найдена, пропускаю")
        return
    s = s.replace(cc_line, cc_line + "\n" +
        'echo "set(CMAKE_CXX_COMPILER $(xcode-select -p)/Toolchains/XcodeDefault.xctoolchain/usr/bin/clang++)" >> toolchain.cmake\n'
        'echo "set(CMAKE_OSX_ARCHITECTURES arm64)" >> toolchain.cmake\n'
        'export CXXFLAGS="$CFLAGS"')
    open(path, "w").write(s)
    print("TDLib: C++ компилятор под iOS arm64 задан")


def apply_patches():
    # Свои изменения клиента: patches/*.patch (git diff), по алфавиту
    pdir = os.path.join(ROOT, "patches")
    if not os.path.isdir(pdir):
        return
    for f in sorted(os.listdir(pdir)):
        if f.endswith(".patch"):
            print("патч:", f)
            subprocess.check_call(["git", "apply", "--whitespace=nowarn", os.path.join(pdir, f)], cwd=ROOT)


if __name__ == "__main__":
    if not os.path.exists(os.path.join(TG, "BUILD")):
        sys.exit("Запускай из корня репозитория Telegram-iOS")
    patch_name()
    patch_server()
    patch_td()
    apply_patches()
    patch_main_icon()
    if shutil.which("sips"):
        patch_png_icons()
    else:
        print("sips не найден (не macOS) — PNG-иконки пропущены")
