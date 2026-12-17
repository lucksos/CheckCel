#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CheckCel — verificação de procedência de celulares (Android via ADB, iPhone via pymobiledevice3).

Arquivos:
  checkcel.py       — este programa (interface + Android)
  checkcel_ios.py   — leitura de iPhone/iPad (opcional; precisa de: pip install pymobiledevice3)
  tacdb.tsv.gz      — base TAC (modelo pelo IMEI). Opcional; sem ela, a checagem IMEI × modelo é pulada.

Requer Python 3 com tkinter. O adb é baixado do site do Google se não for encontrado.
"""

import datetime
import gzip
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
import zipfile
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText

try:
    import checkcel_ios as ios
except Exception:  # pragma: no cover
    ios = None

APP_NAME = "CheckCel"
VERSION = "0.5.0"
GITHUB_REPO = "lucksos/CheckCel"
RELEASE_ASSET = "CheckCel.exe"

# ---------------------------------------------------------------------------
# Configuração (pode editar à vontade)
# ---------------------------------------------------------------------------

OK, WARN, BAD, INFO = "ok", "warn", "bad", "info"
STATUS_LABEL = {OK: "✔  OK", WARN: "▲  Atenção", BAD: "✖  Alerta", INFO: "ℹ  Info"}
STATUS_REPORT = {OK: "OK", WARN: "ATENÇÃO", BAD: "ALERTA", INFO: "INFO"}
STATUS_COLOR = {OK: "#1b7f3b", WARN: "#b36b00", BAD: "#c62828", INFO: "#455a64"}
SEVERITY_ORDER = {BAD: 0, WARN: 1, INFO: 2, OK: 3}

SITE_CELULAR_SEGURO = {
    "key": "celular_seguro",
    "nome": "Celular Seguro (BNCR) — governo federal",
    "url": "https://celularseguro.mj.gov.br",
    "nota": "Exige login gov.br. Menu “Celulares com Restrição” → cole o IMEI.",
}
SITE_ANATEL = {
    "key": "anatel",
    "nome": "Anatel / Celular Legal (ABR Telecom)",
    "url": "https://www.consultaserialaparelho.com.br/public-web/homeSiga",
    "nota": "Cole o IMEI e resolva o captcha. Se o link falhar: gov.br/anatel → Celular Legal.",
}
SITE_APPLE = {
    "key": "apple_cobertura",
    "nome": "Apple — verificar cobertura",
    "url": "https://checkcoverage.apple.com/?locale=pt_BR",
    "nota": "Cole o nº de série. Confira se o modelo mostrado é o mesmo do aparelho.",
}
SITE_OPCOES = ["Não consultado", "Sem restrição", "Com restrição", "Não consegui consultar"]
SITE_STATUS = {"Sem restrição": OK, "Com restrição": BAD, "Não consegui consultar": WARN}
SITE_OPCOES_APPLE = ["Não consultado", "Modelo confere", "Modelo diferente", "Não consegui consultar"]
SITE_STATUS_APPLE = {"Modelo confere": OK, "Modelo diferente": BAD, "Não consegui consultar": WARN}

CHECKLIST_ANDROID = [
    "IMEI da caixa / nota / bandeja do chip bate com o *#06#",
    "Vendedor mostrou a nota fiscal original",
    "Contas removidas e reset de fábrica feito na minha frente",
]
CHECKLIST_IOS = [
    "Peças e histórico (Ajustes › Sobre): sem “peça desconhecida”",
    "Buscar iPhone desativado e Apple ID removido",
    "IMEI da caixa / nota / bandeja bate com Ajustes › Sobre",
    "Vendedor mostrou a nota fiscal original",
    "Apagado na minha frente, sem pedir Apple ID depois",
]

# (padrão, categoria, descrição, gravidade). Padrão: nome exato, "prefixo*" ou "*trecho*".
# A primeira regra que casar vale.
PKG_CATALOG = [
    ("com.google.android.devicelockcontroller", "financeira",
     "Google Device Lock Controller (usado por financeiras). Vem de fábrica em muitos aparelhos "
     "Android 14+; só é problema se o aparelho estiver registrado como gerenciado/financiado "
     "(veja o item “Gerenciamento remoto”).", INFO),
    ("com.samsung.android.kgclient", "financeira",
     "Samsung Knox Guard (cliente). Vem em todo Samsung; o que importa é o estado da trava "
     "(veja o item “Knox Guard”).", INFO),
    ("com.payjoy*", "financeira", "PayJoy — trava de aparelho financiado.", BAD),
    ("*payjoy*", "financeira", "Pacote ligado à PayJoy — trava de aparelho financiado.", BAD),
    ("*parcelex*", "financeira", "Pacote ligado à Parcelex (crediário de celular).", BAD),
    ("com.trustonic.telecoms*", "financeira", "Trustonic — trava de aparelho financiado.", BAD),
    ("*devicelock*", "financeira", "O nome sugere trava de aparelho — confira o que é.", WARN),
    ("*kiosk*", "financeira", "O nome sugere modo quiosque / trava — confira o que é.", WARN),
    ("*crediario*", "financeira", "O nome sugere crediário — confira o que é.", WARN),
    ("*financ*", "financeira", "O nome sugere financiamento — confira (pode ser só app de banco).", WARN),
    # MDM corporativo
    ("com.google.android.apps.work.clouddpc", "corporativo",
     "Android Device Policy (gerenciamento corporativo do Google).", WARN),
    ("com.airwatch.androidagent", "corporativo", "Workspace ONE / AirWatch (MDM corporativo).", WARN),
    ("com.mobileiron*", "corporativo", "Ivanti / MobileIron (MDM corporativo).", WARN),
    ("com.microsoft.windowsintune.companyportal", "corporativo", "Microsoft Intune — Portal da Empresa.", WARN),
    ("com.hexnode*", "corporativo", "Hexnode (MDM corporativo).", WARN),
    ("com.gears42*", "corporativo", "42Gears SureMDM / SureLock.", WARN),
    ("com.manageengine*", "corporativo", "ManageEngine (MDM corporativo).", WARN),
    ("com.promobitech*", "corporativo", "Scalefusion / MobiLock (MDM corporativo).", WARN),
    ("com.sophos.mobilecontrol*", "corporativo", "Sophos Mobile (MDM corporativo).", WARN),
    # acesso remoto / espionagem
    ("com.teamviewer*", "remoto", "TeamViewer (acesso remoto). Legítimo, mas dá controle do aparelho a terceiros.", WARN),
    ("com.anydesk*", "remoto", "AnyDesk (acesso remoto). Legítimo, mas dá controle do aparelho a terceiros.", WARN),
    ("com.sand.airdroid*", "remoto", "AirDroid (acesso/controle remoto).", WARN),
    ("com.rsupport*", "remoto", "RemoteCall / Mobizen (acesso remoto).", WARN),
    ("com.lsdroid.cerberus*", "remoto", "Cerberus (antirroubo com controle remoto — o dono anterior pode travar o aparelho).", WARN),
    ("*mspy*", "remoto", "O nome sugere app espião (mSpy).", WARN),
    ("*flexispy*", "remoto", "O nome sugere app espião (FlexiSPY).", WARN),
    ("*hoverwatch*", "remoto", "O nome sugere app espião (Hoverwatch).", WARN),
    ("*kidsguard*", "remoto", "O nome sugere app de monitoramento (KidsGuard).", WARN),
    # root
    ("com.topjohnwu.magisk", "root", "Magisk (root).", WARN),
    ("io.github.vvb2060.magisk", "root", "Magisk Alpha (root).", WARN),
    ("io.github.huskydg.magisk", "root", "Kitsune Magisk (root).", WARN),
    ("me.weishu.kernelsu", "root", "KernelSU (root).", WARN),
    ("com.rifsxd.ksunext", "root", "KernelSU Next (root).", WARN),
    ("eu.chainfire.supersu", "root", "SuperSU (root).", WARN),
    ("com.noshufou.android.su", "root", "Superuser (root).", WARN),
]
PKG_CAT_NOME = {"financeira": "App de financeira/trava", "corporativo": "App de gerenciamento corporativo",
                "remoto": "App de acesso remoto/monitoramento", "root": "App de root"}
# Pacotes que casariam com alguma regra mas são componentes normais do sistema.
PKG_IGNORE = {
    "com.trustonic.tuiservice", "com.trustonic.teeservice", "com.trustonic.tuiservice.vendor",
}
# Admins de dispositivo comuns e inofensivos (localizar aparelho etc.).
BENIGN_ADMIN_PKGS = {
    "com.google.android.gms", "com.samsung.android.fmm", "com.xiaomi.finddevice",
    "com.android.settings", "com.motorola.ccc.devicemanagement",
}
# Serviços de acessibilidade comuns (leitores de tela do sistema etc.).
BENIGN_ACCESSIBILITY_PREFIXES = (
    "com.google.android.marvin", "com.google.android.accessibility", "com.android.talkback",
    "com.samsung.accessibility", "com.samsung.android.accessibility", "com.android.systemui",
    "com.google.android.apps.accessibility", "com.miui.accessibility", "com.motorola.",
)
# Lojas oficiais (apps instalados por elas não contam como "fora da loja").
KNOWN_STORES = {
    "com.android.vending", "com.sec.android.app.samsungapps", "com.xiaomi.market", "com.xiaomi.mipicks",
    "com.huawei.appmarket", "com.amazon.venezia", "com.heytap.market", "com.oppo.market",
    "com.bbk.appstore", "com.google.android.apps.work.clouddpc",
}
ACCOUNT_TYPES = {
    "com.google": ("Conta Google", "ativa a proteção contra reset (FRP)"),
    "com.osp.app.signin": ("Conta Samsung", "pode ativar o bloqueio de reativação (Find My Mobile)"),
    "com.xiaomi": ("Conta Xiaomi (Mi)", "o bloqueio Mi Cloud é muito difícil de remover sem o dono"),
    "com.huawei.hwid": ("HUAWEI ID", "pode ativar o bloqueio de ativação"),
}
# CSC (firmware) Samsung do Brasil
SAMSUNG_CSC_BR = {"ZTO", "ZTA", "ZTM", "ZTR", "ZVV"}
APPLE_REGIOES = {"LL/A": "EUA", "BR/A": "Brasil", "BZ/A": "Brasil", "CH/A": "China", "J/A": "Japão",
                 "B/A": "Reino Unido", "C/A": "Canadá"}
# Prefixos (Reporting Body Identifier) válidos para IMEI — filtra IMSI, ICCID etc.
IMEI_RBI = {"01", "10", "30", "33", "35", "44", "45", "49", "50", "51", "52", "53", "54",
            "86", "91", "98", "99"}
MAJOR_BRANDS = {"SAMSUNG", "APPLE", "MOTOROLA", "XIAOMI", "LG", "HUAWEI", "NOKIA", "OPPO", "VIVO", "REALME",
                "ONEPLUS", "GOOGLE", "ASUS", "SONY", "POCO", "REDMI", "INFINIX", "TECNO", "HONOR", "ZTE"}
BRAND_ALIASES = {"HMD GLOBAL": {"NOKIA", "HMD"}, "XIAOMI": {"XIAOMI", "REDMI", "POCO"},
                 "MOTOROLA": {"MOTOROLA", "LENOVO"}, "GOOGLE": {"GOOGLE", "PIXEL"}}

PLATFORM_TOOLS_URL = {
    "win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
    "linux": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip",
    "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
}

AJUDA_ANDROID = """Como conectar o Android:

1. No celular: Configurações → Sobre o telefone → toque 7 vezes em “Número da versão” (ou “Versão MIUI”, “Número de compilação”…).
2. Volte e entre em “Opções do desenvolvedor” → ative “Depuração USB”.
3. Ligue o cabo USB (de dados, não só de carga) no PC.
4. No celular aparece “Permitir depuração USB?” → toque em Permitir.

Se o celular não aparece: troque o cabo/porta e instale o driver USB do fabricante (ex.: Samsung USB Driver, Motorola Device Manager).

Se a opção “Depuração USB” ou “Opções do desenvolvedor” estiver bloqueada ou cinza, isso já é um sinal de alerta: costuma ser trava de empresa ou de financeira."""

AJUDA_IOS = """Como conectar o iPhone:

1. No PC: instale o app “Dispositivos Apple” (Microsoft Store) ou o iTunes. Eles trazem o driver/serviço que o programa usa.
2. Ligue o iPhone no cabo e desbloqueie a tela.
3. Aparece “Confiar neste computador?” → toque em Confiar e digite o código do iPhone.
4. Clique em Varrer.

O vendedor precisa desbloquear o aparelho. Se ele não sabe o código, não compre.

Não é preciso ativar nada no iPhone e nada é instalado nele. Depois da verificação você pode remover a confiança em Ajustes → Geral → Transferir ou Redefinir → Redefinir → Redefinir Localização e Privacidade."""

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# ---------------------------------------------------------------------------
# Funções auxiliares (sem interface — fáceis de testar)
# ---------------------------------------------------------------------------


def luhn_ok(num):
    if not num or not num.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(num)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def imei_valido(s):
    return bool(s) and len(s) == 15 and s.isdigit() and luhn_ok(s)


def imei_plausivel(s):
    return imei_valido(s) and s[:2] in IMEI_RBI


def digits(s):
    return re.sub(r"\D", "", s or "")


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def mask_emails(text):
    return EMAIL_RE.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)


def match_pkg(pkg, pattern):
    if pattern.startswith("*") and pattern.endswith("*"):
        return pattern[1:-1] in pkg
    if pattern.endswith("*"):
        return pkg.startswith(pattern[:-1])
    return pkg == pattern


def catalog_match(pkg):
    if pkg in PKG_IGNORE:
        return None
    for pattern, cat, desc, sev in PKG_CATALOG:
        if match_pkg(pkg, pattern):
            return cat, desc, sev
    return None


def parse_getprop(out):
    props = {}
    for m in re.finditer(r"^\[([^\]]+)\]:\s*\[(.*)\]\s*$", out, re.M):
        props[m.group(1)] = m.group(2)
    return props


def parse_pkgs(out):
    return [m.group(1).strip() for m in re.finditer(r"^package:(\S+)", out, re.M)]


def parse_installers(out):
    res = {}
    for m in re.finditer(r"^package:(\S+)\s+installer=(\S+)", out, re.M):
        res[m.group(1)] = m.group(2)
    return res


def parse_devices(out):
    devs = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        rest = parts[1:]
        state = "no permissions" if rest[:2] == ["no", "permissions"] else rest[0]
        info = dict(p.split(":", 1) for p in rest if ":" in p)
        devs.append({"serial": parts[0], "state": state, "model": info.get("model", "")})
    return devs


def parse_parcel_string(out):
    """Decodifica a String devolvida por `service call` (UTF-16 em palavras de 32 bits)."""
    words = []
    for line in out.splitlines():
        line = line.split("'", 1)[0]
        if "0x" in line and ":" in line:
            line = line.split(":", 1)[1]
        words += re.findall(r"\b[0-9a-fA-F]{8}\b", line)
    if len(words) < 2 or int(words[0], 16) != 0:
        return None
    n = int(words[1], 16)
    if n <= 0 or n > 64:
        return None
    chars = []
    for w in words[2:]:
        v = int(w, 16)
        chars.append(chr(v & 0xFFFF))
        chars.append(chr((v >> 16) & 0xFFFF))
    return "".join(chars[:n])


def text_blocks(text, header_regex):
    """Devolve [(linha_cabeçalho, [linhas mais indentadas abaixo dela])] — formato do dumpsys."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        if re.search(header_regex, line):
            ind = len(line) - len(line.lstrip())
            blk = []
            for l2 in lines[i + 1:]:
                if not l2.strip():
                    break
                if len(l2) - len(l2.lstrip()) <= ind:
                    break
                blk.append(l2)
            out.append((line.strip(), blk))
    return out


def pkgs_in_block(header, blk):
    txt = header + "\n" + "\n".join(blk)
    pk = re.findall(r"ComponentInfo\{([^/}]+)/", txt) + re.findall(r"package=([\w.]+)", txt)
    seen = []
    for p in pk:
        if p not in seen:
            seen.append(p)
    return seen


def parse_device_policy(out):
    res = {"device_owner": [], "profile_owner": [], "admins": [], "restricoes": [], "financiado": False}
    for header, blk in text_blocks(out, r"^\s*Device Owner:"):
        res["device_owner"] += [p for p in pkgs_in_block(header, blk) if p not in res["device_owner"]]
    for header, blk in text_blocks(out, r"^\s*Profile Owner"):
        res["profile_owner"] += [p for p in pkgs_in_block(header, blk) if p not in res["profile_owner"]]
    for _header, blk in text_blocks(out, r"^\s*Enabled Device Admins"):
        for l2 in blk:
            m = re.match(r"^\s*([A-Za-z][\w.]*)/([\w.$]+):?\s*$", l2)
            if m and m.group(1) not in res["admins"]:
                res["admins"].append(m.group(1))
    for r in ("no_factory_reset", "no_debugging_features", "no_safe_boot", "no_config_date_time",
              "no_add_user", "no_install_unknown_sources"):
        if r in out:
            res["restricoes"].append(r)
    if re.search(r"DEVICE_OWNER_TYPE_FINANCED|financed", out, re.I):
        res["financiado"] = True
    return res


def parse_accounts(out):
    accs = []
    for m in re.finditer(r"Account \{name=([^,}]+), type=([^}\s]+)\}", out):
        item = (m.group(1).strip(), m.group(2).strip())
        if item not in accs:
            accs.append(item)
    return accs


def imeis_from_text(texts):
    found = []
    for t in texts:
        cands = re.findall(r"(?<!\d)\d{15}(?!\d)", t)
        if not cands:
            cands = [digits(m) for m in re.findall(r"(?<!\d)\d(?:[ -]?\d){14}(?![\d])", t)]
        for c in cands:
            if imei_plausivel(c) and c not in found:
                found.append(c)
    return found


def ui_texts(xml_text):
    texts = []
    try:
        root = ET.fromstring(xml_text)
        for node in root.iter("node"):
            for attr in ("text", "content-desc"):
                v = node.get(attr)
                if v:
                    texts.append(v)
    except ET.ParseError:
        texts = [xml_text]
    return texts


def imei_null_in_texts(texts):
    """Detecta tela do *#06# mostrando IMEI nulo/apagado."""
    for i, t in enumerate(texts):
        if "IMEI" in t.upper():
            window = t + " " + (texts[i + 1] if i + 1 < len(texts) else "")
            if re.search(r"\b(null|unknown|desconhecido)\b|(?<!\d)0{14,15}(?!\d)", window, re.I):
                return True
    return False


def parse_first_install(out):
    dates = []
    for m in re.finditer(r"firstInstallTime=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", out):
        try:
            dates.append(datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            pass
    return min(dates) if dates else None


def tac_model_verdict(spec_brand, spec, dev_brands, model_code):
    """Compara o modelo indicado pelo TAC com o aparelho. Retorna (status, explicação)."""
    nm, ns = norm(model_code), norm(spec)
    if nm and len(nm) >= 4 and nm in ns:
        return OK, "o modelo indicado pelo IMEI é o mesmo do aparelho"
    if nm and len(nm) >= 6 and nm[:-1] in ns:
        return OK, "o IMEI indica o mesmo modelo (variante regional diferente)"
    spec_up = (spec_brand + " " + spec).upper()
    expanded = set()
    for b in dev_brands:
        b = (b or "").upper().strip()
        if b:
            expanded |= BRAND_ALIASES.get(b, {b})
    if any(b in spec_up for b in expanded):
        return WARN, "o IMEI pertence a OUTRO modelo da mesma marca"
    if spec_brand.upper() in MAJOR_BRANDS and expanded & MAJOR_BRANDS:
        return BAD, "o IMEI pertence a OUTRA MARCA"
    return WARN, "a marca/modelo do IMEI não bate com o aparelho"


def deep_find(obj, keys, _depth=0):
    """Procura a primeira ocorrência (não vazia) de qualquer uma das chaves, em dicionários aninhados."""
    if _depth > 8:
        return None
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if v not in (None, "", [], {}):
                return v
        for v in obj.values():
            r = deep_find(v, keys, _depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = deep_find(v, keys, _depth + 1)
            if r is not None:
                return r
    return None


def apple_ref_cycles(product_name):
    """Ciclos em que a Apple projeta a bateria para manter 80%: 1000 (iPhone 15 em diante) ou 500."""
    name = product_name or ""
    m = re.search(r"iPhone (\d+)", name)
    if m and int(m.group(1)) >= 15:
        return 1000
    if "iPhone Air" in name:
        return 1000
    return 500


def parse_date_br(text):
    t = (text or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%m/%Y"):
        try:
            return datetime.datetime.strptime(t, fmt)
        except ValueError:
            pass
    return None


def as_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, list) and v and isinstance(v[0], (int, float)):
        return int(v[0])
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None


APPLE_EPOCH = datetime.datetime(2001, 1, 1)


def decode_ascii_int(v):
    """Alguns campos da bateria são texto guardado como número (ex.: 61784013680697 -> "816009")."""
    if isinstance(v, int) and v > 0:
        b = v.to_bytes((v.bit_length() + 7) // 8, "big")
        if b and all(32 <= c < 127 for c in b):
            return b.decode("ascii")
    return None


def ios_battery_metrics(battery, extra=None):
    """Extrai os números da bateria (os nomes mudam entre versões do iOS; procura em todos os lugares)."""
    src = {"main": battery or {}, "extra": extra or {}}

    def num(*keys):
        return as_int(deep_find(src, list(keys)))

    m = {
        "cycles": num("CycleCount"),
        "design": num("DesignCapacity"),
        "raw_full": None,
        "nominal": None,
        "ios_pct": num("MaximumCapacityPercent"),
        "last_qmax_cycles": num("CycleCountLastQmax"),
        "op_hours": num("TotalOperatingTime"),
        "qmax": num("Qmax"),
        "max_fcc": num("MaximumFCC"),
        "min_fcc": num("MinimumFCC"),
        "gauge_resets": num("GaugeResetCounter"),
        "lt_resets": num("ResetCnt"),
        "perm_failure": num("PermanentFailureStatus"),
        "manufacture": deep_find(src, ["ManufactureDate", "BatteryManufactureDate"]),
        "serial": deep_find(src, ["Serial", "BatterySerialNumber"]),
        "first_use_chip": None,
    }
    code = decode_ascii_int(m["manufacture"])
    if code:
        m["manufacture"] = code
    fu = num("DateOfFirstUse")
    if fu and fu > 100_000_000:  # segundos desde 01/01/2001 (padrão da Apple)
        try:
            m["first_use_chip"] = APPLE_EPOCH + datetime.timedelta(seconds=fu)
        except OverflowError:
            pass
    for key in ("AppleRawMaxCapacity", "FullChargeCapacity"):
        v = num(key)
        if v and v > 300:  # valores pequenos são porcentagem, não mAh
            m["raw_full"], m["raw_key"] = v, key
            break
    v = num("NominalChargeCapacity")
    if v and v > 300:
        m["nominal"] = v
    if m["raw_full"] is None and m["nominal"]:
        m["raw_full"], m["raw_key"] = m["nominal"], "NominalChargeCapacity"
    d = m["design"]
    m["raw_pct"] = round(m["raw_full"] * 100 / d) if m["raw_full"] and d else None
    m["nominal_pct"] = round(m["nominal"] * 100 / d) if m["nominal"] and d else None
    return m


def ios_battery_findings(m, product_name, settings_pct=None, first_use=None, today=None):
    """Regras de bateria do iPhone. Devolve [(id, status, título, detalhe)]."""
    out = []
    today = today or datetime.datetime.now()
    cycles, raw_pct, ios_pct = m.get("cycles"), m.get("raw_pct"), m.get("ios_pct")
    shown = settings_pct if settings_pct is not None else ios_pct
    shown_src = "nos Ajustes (digitado)" if settings_pct is not None else "pelo próprio iOS"
    ref = apple_ref_cycles(product_name)

    # 0) resumo
    bits, lines = [], []
    if cycles is not None:
        bits.append(f"{cycles} ciclos")
        lines.append(f"Ciclos de carga: {cycles}")
    nominal_pct = m.get("nominal_pct")
    if raw_pct is not None:
        bits.append(f"~{raw_pct}% pelos dados brutos")
        lines.append(f"Capacidade máxima medida: {m['raw_full']} de {m['design']} mAh ({raw_pct}%) [{m.get('raw_key')}]")
    if nominal_pct is not None and m.get("raw_key") != "NominalChargeCapacity":
        lines.append(f"Capacidade nominal: {m['nominal']} de {m['design']} mAh ({nominal_pct}%) — é o valor que o 3uTools "
                     "costuma mostrar")
    if ios_pct is not None:
        lines.append(f"Capacidade máxima informada pelo iOS (MaximumCapacityPercent): {ios_pct}%")
    if settings_pct is not None:
        lines.append(f"Saúde digitada (Ajustes): {settings_pct}%")
    if m.get("qmax") and m.get("design"):
        lines.append(f"Qmax (capacidade química medida): {m['qmax']} mAh ({round(m['qmax'] * 100 / m['design'])}%)")
    if m.get("op_hours") is not None:
        lines.append(f"Tempo total de operação registrado: {m['op_hours']} h")
    if m.get("last_qmax_cycles") is not None:
        lines.append(f"Ciclos na última calibração (CycleCountLastQmax): {m['last_qmax_cycles']}")
    if m.get("max_fcc") and m.get("design"):
        lines.append(f"Maior capacidade já registrada: {m['max_fcc']} mAh ({round(m['max_fcc'] * 100 / m['design'])}%)"
                     + (f"; menor: {m['min_fcc']} mAh" if m.get("min_fcc") else ""))
    if m.get("first_use_chip"):
        lines.append(f"1º uso registrado no chip da bateria: {m['first_use_chip']:%d/%m/%Y}")
    if m.get("gauge_resets") is not None or m.get("lt_resets") is not None:
        lines.append(f"Reinicializações do chip: GaugeResetCounter={m.get('gauge_resets')}, ResetCnt={m.get('lt_resets')}")
    if m.get("manufacture"):
        lines.append(f"Código de fabricação: {m['manufacture']}")
    if m.get("serial"):
        lines.append(f"Nº de série da bateria: {m['serial']}")
    low = min(x for x in (raw_pct, nominal_pct, 999) if x is not None)
    st = WARN if low < 80 else INFO
    title = "Bateria: " + (", ".join(bits) if bits else "dados limitados") + (" — desgastada" if st == WARN else "")
    out.append(("bateria", st, title, "\n".join(lines) + "\n\nAbaixo de 80% a Apple recomenda a troca."))

    # 1) ciclos × saúde (referência Apple por geração)
    if cycles is not None and cycles >= 200:
        spec_val = max(0, round(100 - 20 * cycles / ref))
        best_val = max(0, round(100 - 10 * cycles / ref))
        texto_ref = (f"Referência da Apple para este modelo: 80% com {ref} ciclos. Com {cycles} ciclos, o esperado "
                     f"fica entre ~{spec_val}% (desgaste no ritmo previsto) e ~{best_val}% (metade do ritmo previsto, "
                     "bateria excepcional).")
        altos = []
        if shown is not None and shown > best_val:
            altos.append(f"{shown}% {shown_src}")
        if raw_pct is not None and raw_pct > best_val:
            altos.append(f"{raw_pct}% pelos dados brutos")
        if altos:
            out.append(("bateria_ciclos", WARN, f"Saúde alta demais para {cycles} ciclos ({', '.join(altos)})",
                        texto_ref + "\n\nUma saúde acima disso é muito improvável: ou a estimativa está errada, ou os "
                        "dados de saúde foram reprogramados. Para negociar, considere o valor mais baixo."))
        else:
            out.append(("bateria_ciclos", OK, f"Saúde coerente com {cycles} ciclos", texto_ref))

    # 2) o que o iOS mostra × dados brutos
    if shown is not None and raw_pct is not None:
        diff = shown - raw_pct
        if diff >= 8:
            out.append(("bateria_diferenca", WARN, f"iOS mostra {shown}%, mas os dados brutos indicam {raw_pct}%",
                        f"Diferença de {diff} pontos (valor {shown_src}). Pequenas diferenças são normais, porque cada "
                        "um calcula de um jeito, mas acima de ~8 pontos o número mais alto merece desconfiança, ainda "
                        "mais se a saúde também estiver alta demais para os ciclos."))
        else:
            out.append(("bateria_diferenca", OK, f"iOS ({shown}%) e dados brutos ({raw_pct}%) próximos",
                        f"Diferença de {diff} pontos — normal."))

    # 3) capacidade acima da de fábrica
    if raw_pct is not None and raw_pct > 105 and (cycles or 0) > 50:
        out.append(("bateria_acima", WARN, f"Capacidade acima da de fábrica ({raw_pct}%) com {cycles} ciclos",
                    "Bateria usada informando mais capacidade do que a de fábrica é sinal clássico de bateria "
                    "paralela ou chip reprogramado."))

    # 4) coerência interna dos contadores
    oh = m.get("op_hours")
    if m.get("perm_failure"):
        out.append(("bateria_falha", BAD, "Bateria com falha permanente registrada no chip",
                    f"PermanentFailureStatus = {m['perm_failure']}. A bateria registrou uma falha grave; troca necessária."))
    gr, lr = m.get("gauge_resets"), m.get("lt_resets")
    if gr is not None or lr is not None:
        n = (gr or 0) + (lr or 0)
        if n > 0:
            out.append(("bateria_chip", WARN, f"Chip da bateria já foi reiniciado ({n}x)",
                        f"GaugeResetCounter = {gr}, ResetCnt = {lr}. Reinicializações acontecem quando a bateria é "
                        "desconectada em reparos ou descarrega totalmente, mas também quando o chip é reprogramado. "
                        "Pergunte se a bateria já foi mexida."))
        else:
            out.append(("bateria_chip", OK, "Chip da bateria nunca foi reiniciado",
                        "GaugeResetCounter = 0 e ResetCnt = 0: nenhum sinal de reinicialização ou reprogramação do chip "
                        "(uma reprogramação muito bem feita ainda poderia escapar, mas não é o comum)."))
    lq = m.get("last_qmax_cycles")
    if lq is not None and cycles is not None and lq > cycles + 10:
        out.append(("bateria_coerencia", BAD, "Contador de ciclos foi reduzido",
                    f"A bateria registrou {lq} ciclos na última calibração, mas hoje informa {cycles}. O contador "
                    "só aumenta; um número menor indica que os ciclos foram zerados ou reprogramados."))
    if oh is not None and cycles is not None and cycles < 30 and oh > 2000:
        out.append(("bateria_horas", BAD, f"Só {cycles} ciclos, mas {oh} horas de uso registradas",
                    "Poucos ciclos com milhares de horas de operação indicam contador de ciclos zerado."))
    fu_src = "digitado"
    if m.get("first_use_chip"):
        first_use, fu_src = m["first_use_chip"], "registrado no chip da bateria"
    if first_use and oh is not None:
        dias_cal = (today - first_use).days
        dias_op = oh / 24
        if dias_op + 30 < dias_cal:
            out.append(("bateria_horas_uso", BAD, "Tempo de operação da bateria menor que o tempo desde o 1º uso",
                        f"O chip registra {oh} h ({dias_op:.0f} dias) de operação, mas o 1º uso foi há {dias_cal} dias. "
                        "O contador de tempo só aumenta: isso indica chip zerado ou reprogramado."))
        elif dias_op > dias_cal + 365:
            out.append(("bateria_horas_uso", WARN, "Bateria funcionou muito tempo antes do 1º uso",
                        f"{dias_op:.0f} dias de operação contra {dias_cal} dias desde o 1º uso. Pode ser bateria que ficou "
                        "muito tempo em estoque, ou de outro aparelho."))
        else:
            out.append(("bateria_horas_uso", OK, "Tempo de operação coerente com o 1º uso",
                        f"{oh} h de operação ≈ {dias_op:.0f} dias, contra {dias_cal} dias desde o 1º uso "
                        f"({first_use:%d/%m/%Y}, {fu_src}). A diferença é o período entre a fabricação e a venda."))
    if first_use and cycles:
        dias = max(1, (today - first_use).days)
        por_dia = cycles / dias
        if por_dia > 3:
            st, titulo = WARN, f"{por_dia:.1f} ciclos por dia desde o 1º uso — incoerente".replace(".", ",", 1)
            det = ("Mais de 3 ciclos completos por dia, todos os dias, é praticamente impossível. A data de primeiro "
                   "uso ou o contador de ciclos não batem.")
        else:
            st, titulo = OK, f"{por_dia:.1f} ciclos por dia desde o 1º uso".replace(".", ",", 1)
            det = ("Ritmo possível (1,5 a 2 por dia é uso pesado, mas real). Os ciclos parecem verdadeiros.")
        out.append(("bateria_ritmo", st, titulo, f"1º uso: {first_use:%d/%m/%Y} ({dias} dias, {fu_src})\n\n" + det))
    return out


def resource_path(name):
    base = getattr(sys, "_MEIPASS", None)
    for d in ([base] if base else []) + [app_dir()]:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def tac_lookup_file(path, tacs):
    """Procura os TACs (8 dígitos) no arquivo tacdb.tsv.gz. Devolve {tac: (marca, especificação)}."""
    want = set(tacs)
    found = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line[:8] in want:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3:
                    found[parts[0]] = (parts[1], parts[2])
                    if len(found) == len(want):
                        break
    return found


def parse_version(s):
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:3]) if nums else (0,)


def fetch_latest_release(repo=GITHUB_REPO, timeout=15):
    """Consulta a última versão publicada no GitHub (releases)."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": f"{APP_NAME}/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    asset = next((a for a in data.get("assets") or [] if a.get("name") == RELEASE_ASSET), None) or {}
    return {"tag": data.get("tag_name", ""), "version": parse_version(data.get("tag_name", "")),
            "notes": data.get("body") or "", "url": data.get("html_url", ""),
            "asset_url": asset.get("browser_download_url"), "asset_size": asset.get("size")}


def wait_pid_exit(pid, timeout=60):
    """Espera o processo terminar (Windows: WaitForSingleObject; outros: sinal 0)."""
    if not pid:
        return
    deadline = time.time() + timeout
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
            if h:
                k32.WaitForSingleObject(h, int(timeout * 1000))
                k32.CloseHandle(h)
            return
        except Exception:
            pass
    while time.time() < deadline:
        try:
            os.kill(int(pid), 0)
        except OSError:
            return
        time.sleep(0.5)


def show_native_error(msg):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, APP_NAME, 0x10)
            return
        except Exception:
            pass
    print(msg, file=sys.stderr)


def finish_update(args):
    """Executado pelo .exe NOVO: espera o antigo fechar, copia-se por cima dele e abre o programa."""
    try:
        i = args.index("--finish-update")
        old_path = args[i + 1]
        pids = [int(x) for x in args[i + 2:] if x.isdigit()]
    except (ValueError, IndexError):
        show_native_error("Parâmetros de atualização inválidos.")
        return
    for pid in pids:
        wait_pid_exit(pid, 60)
    last_err = None
    for _ in range(60):
        try:
            shutil.copyfile(sys.executable, old_path)
            last_err = None
            break
        except OSError as e:
            last_err = e
            time.sleep(1)
    if last_err is not None:
        show_native_error(f"Não consegui substituir o programa antigo:\n{old_path}\n\n{last_err}\n\n"
                          f"A versão nova continua em:\n{sys.executable}")
        return
    subprocess.Popen([old_path], close_fds=True, cwd=os.path.dirname(old_path) or None)


def cleanup_update_leftover():
    """Na abertura, apaga o CheckCel.new.exe que sobrou da atualização (com algumas tentativas)."""
    if not getattr(sys, "frozen", False):
        return
    base, ext = os.path.splitext(sys.executable)
    leftover = base + ".new" + ext
    if os.path.normcase(leftover) == os.path.normcase(sys.executable):
        return

    def work():
        for _ in range(20):
            if not os.path.exists(leftover):
                return
            try:
                os.remove(leftover)
                return
            except OSError:
                time.sleep(1)

    threading.Thread(target=work, daemon=True).start()


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, APP_NAME)


def adb_exe_name():
    return "adb.exe" if os.name == "nt" else "adb"


def find_adb():
    exe = adb_exe_name()
    for c in (os.path.join(app_dir(), "platform-tools", exe), os.path.join(app_dir(), exe),
              os.path.join(data_dir(), "platform-tools", exe)):
        if os.path.isfile(c):
            return c
    return shutil.which("adb")


def indent(text, pad="    "):
    return "\n".join(pad + l for l in text.splitlines()) if text.strip() else pad + "(sem saída)"


# ---------------------------------------------------------------------------
# Aplicativo (janela, log, terminal, base TAC)
# ---------------------------------------------------------------------------


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.log_lock = threading.Lock()
        self.log_lines = []
        self.term = None
        self.tac_path = resource_path("tacdb.tsv.gz")
        self.tac_cache = {}
        self.tac_lock = threading.Lock()
        self.update_info = None
        self.update_buttons = []
        self._update_busy = False

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.android = AndroidPanel(self, self.nb)
        self.ios = IosPanel(self, self.nb)
        self.nb.add(self.android, text="   Android   ")
        self.nb.add(self.ios, text="   iPhone   ")

        self.root.after(80, self._drain)
        self.root.after(300, self._startup)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _startup(self):
        self.log(f"{APP_NAME} {VERSION} — Python {sys.version.split()[0]} — {sys.platform}")
        self.log(f"Base TAC: {self.tac_path or 'não encontrada (checagem IMEI × modelo desativada)'}")
        self.android.startup()
        self.ios.startup()
        cleanup_update_leftover()
        self.root.after(2500, lambda: self.check_update(silent=True))

    def ui(self, fn, *args):
        self.q.put((fn, args))

    def _drain(self):
        try:
            while True:
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    self.log("ERRO na interface:\n" + traceback.format_exc())
        except queue.Empty:
            pass
        self.root.after(80, self._drain)

    def log(self, msg):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        text = "\n".join(f"[{stamp}] {l}" if i == 0 else l for i, l in enumerate(str(msg).splitlines() or [""]))
        with self.log_lock:
            self.log_lines.append(text)
            if len(self.log_lines) > 5000:
                del self.log_lines[:1000]
        self.ui(self._term_append, text)

    def focus_panel(self, panel):
        """Muda para a aba do aparelho que acabou de conectar, se a outra estiver ociosa."""
        other = self.ios if panel is self.android else self.android
        if not other.connected() and self.nb.select() != str(panel):
            self.nb.select(panel)

    # ---- base TAC
    def tac_get(self, tacs, callback):
        """Busca TACs em segundo plano e chama callback() na interface quando terminar."""
        if not self.tac_path:
            return
        with self.tac_lock:
            missing = [t for t in tacs if t not in self.tac_cache]
        if not missing:
            callback()
            return

        def work():
            try:
                found = tac_lookup_file(self.tac_path, missing)
            except Exception:
                self.log("Erro ao ler a base TAC:\n" + traceback.format_exc())
                found = {}
            with self.tac_lock:
                for t in missing:
                    self.tac_cache[t] = found.get(t)
            self.log(f"Base TAC: {', '.join(f'{t}={found.get(t, (None, None))[1]}' for t in missing)}")
            self.ui(callback)

        threading.Thread(target=work, daemon=True).start()

    # ---- atualização
    def set_update_text(self, text):
        for b in self.update_buttons:
            b.configure(text=text)

    def on_update_button(self):
        if self.update_info and self.update_info["version"] > parse_version(VERSION):
            self._offer_update(self.update_info)
        else:
            self.check_update(silent=False)

    def check_update(self, silent=False):
        if self._update_busy:
            return
        self._update_busy = True
        if not silent:
            self.set_update_text("Procurando…")
        threading.Thread(target=self._update_worker, args=(silent,), daemon=True).start()

    def _update_worker(self, silent):
        try:
            info = fetch_latest_release()
            self.log(f"Atualização: última versão publicada {info['tag'] or '?'} (esta: {VERSION})")
            self.ui(self._update_result, info, None, silent)
        except Exception as e:
            self.log(f"Atualização: não consegui consultar o GitHub — {type(e).__name__}: {e}")
            self.ui(self._update_result, None, e, silent)
        finally:
            self._update_busy = False

    def _update_result(self, info, err, silent):
        if err is not None:
            self.set_update_text("Atualizações")
            if not silent:
                msg = f"{type(err).__name__}: {err}"
                if isinstance(err, urllib.error.HTTPError) and err.code == 404:
                    msg = ("Nenhuma versão publicada foi encontrada. O repositório precisa estar público e ter "
                           "pelo menos uma versão (release) gerada pelo GitHub Actions.")
                messagebox.showwarning("Atualizações", f"Não consegui verificar atualizações.\n\n{msg}")
            return
        if info["version"] <= parse_version(VERSION):
            self.update_info = None
            self.set_update_text("Atualizações")
            if not silent:
                messagebox.showinfo("Atualizações", f"Você já está na versão mais recente ({VERSION}).")
            return
        self.update_info = info
        self.set_update_text(f"⬆ Atualizar para {info['tag']}")
        if not silent:
            self._offer_update(info)

    def _offer_update(self, info):
        notes = info["notes"].strip()
        if len(notes) > 1200:
            notes = notes[:1200] + "…"
        head = f"Versão {info['tag']} disponível (você tem a {VERSION}).\n\nNovidades:\n{notes or '(sem notas)'}\n\n"
        frozen_win = getattr(sys, "frozen", False) and os.name == "nt"
        if not frozen_win or not info.get("asset_url"):
            if messagebox.askyesno("Atualização disponível", head + "A troca automática só funciona no .exe do "
                                   "Windows. Abrir a página da versão no navegador?"):
                webbrowser.open(info["url"])
            return
        if not messagebox.askyesno("Atualização disponível", head + "Baixar e instalar agora? O programa vai "
                                   "fechar e abrir de novo já atualizado."):
            return
        self._update_busy = True
        for b in self.update_buttons:
            b.configure(state="disabled")
        threading.Thread(target=self._download_update, args=(info,), daemon=True).start()

    def _download_update(self, info):
        exe = sys.executable
        base, ext = os.path.splitext(exe)
        target = base + ".new" + ext
        try:
            self.log(f"Atualização: baixando {info['asset_url']} -> {target}")
            req = urllib.request.Request(info["asset_url"], headers={"User-Agent": f"{APP_NAME}/{VERSION}"})
            total = info.get("asset_size") or 0
            done = 0
            with urllib.request.urlopen(req, timeout=60) as r, open(target, "wb") as f:
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        self.ui(self.set_update_text, f"Baixando… {done * 100 // total}%")
            with open(target, "rb") as f:
                magic = f.read(2)
            if magic != b"MZ" or done < 1_000_000 or (total and done != total):
                raise RuntimeError(f"arquivo baixado parece incompleto ({done} de {total} bytes)")
            self.log("Atualização: download concluído; reiniciando para trocar o programa")
            pids = [str(os.getpid())]
            try:
                pids.append(str(os.getppid()))  # no .exe de arquivo único, o processo pai também segura o arquivo
            except Exception:
                pass
            subprocess.Popen([target, "--finish-update", exe] + pids, close_fds=True,
                             cwd=os.path.dirname(exe) or None)
            self.ui(self._quit_for_update)
        except PermissionError as e:
            self.log(f"Atualização: sem permissão para gravar ao lado do programa — {e}")
            self.ui(self._update_failed, "Sem permissão para gravar na pasta do programa. Mova o CheckCel.exe para "
                                         "uma pasta sua (ex.: Documentos) ou baixe pela página da versão.", info)
        except Exception as e:
            self.log("Atualização: falha no download:\n" + traceback.format_exc())
            try:
                os.remove(target)
            except OSError:
                pass
            self.ui(self._update_failed, f"{type(e).__name__}: {e}", info)

    def _update_failed(self, msg, info):
        self._update_busy = False
        for b in self.update_buttons:
            b.configure(state="normal")
        self.set_update_text(f"⬆ Atualizar para {info['tag']}")
        if messagebox.askyesno("Atualização", f"A atualização falhou:\n\n{msg}\n\nAbrir a página da versão no "
                               "navegador para baixar manualmente?"):
            webbrowser.open(info["url"])

    def _quit_for_update(self):
        self.android.shutdown()
        self.root.destroy()

    # ---- terminal
    def show_terminal(self):
        if self.term and self.term[0].winfo_exists():
            self.term[0].deiconify()
            self.term[0].lift()
            return
        top = tk.Toplevel(self.root)
        top.title(f"Terminal — log do {APP_NAME}")
        top.geometry("920x520")
        bar = ttk.Frame(top, padding=6)
        bar.pack(fill="x")
        txt = ScrolledText(top, font=("Consolas", 9), wrap="word")
        txt.pack(fill="both", expand=True)
        ttk.Button(bar, text="Copiar log", command=self._copy_log).pack(side="left")
        ttk.Button(bar, text="Salvar log…", command=self._save_log).pack(side="left", padx=4)
        ttk.Button(bar, text="Limpar", command=self._clear_log).pack(side="left")
        ttk.Label(bar, text="E-mails aparecem mascarados. Copie e cole o log na conversa se algo der errado.",
                  foreground="#555").pack(side="left", padx=10)
        with self.log_lock:
            content = "\n".join(self.log_lines)
        txt.insert("end", content + ("\n" if content else ""))
        txt.see("end")
        txt.configure(state="disabled")
        self.term = (top, txt)

    def _term_append(self, text):
        if self.term and self.term[0].winfo_exists():
            t = self.term[1]
            t.configure(state="normal")
            t.insert("end", text + "\n")
            t.see("end")
            t.configure(state="disabled")

    def log_text(self):
        with self.log_lock:
            return (f"{APP_NAME} {VERSION} — Python {sys.version.split()[0]} — {sys.platform}\n"
                    f"adb: {self.android.adb}\n\n" + "\n".join(self.log_lines))

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()

    def _copy_log(self):
        self.copy(self.log_text())

    def _save_log(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="CheckCel_log.txt",
                                         filetypes=[("Texto", "*.txt")])
        if p:
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.log_text())

    def _clear_log(self):
        with self.log_lock:
            self.log_lines.clear()
        if self.term and self.term[0].winfo_exists():
            t = self.term[1]
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.configure(state="disabled")

    def _on_close(self):
        self.android.shutdown()
        self.root.destroy()


# ---------------------------------------------------------------------------
# Painel genérico (resultados, IMEI, consultas, conferência, relatório)
# ---------------------------------------------------------------------------


class CheckPanel(ttk.Frame):
    PLATFORM = "?"
    SITES = []
    CHECKLIST = []
    AJUDA = ""
    EXTRA_FIELDS = []  # [(chave, rótulo, tem botão Copiar)]

    def __init__(self, app, parent):
        super().__init__(parent)
        self.app = app
        self.busy = False
        self.polling = False
        self.results = {}
        self.res_seq = 0
        self.device_info = {}
        self.imei_sources = {}  # imei -> [fontes]
        self.site_vars = {}
        self.check_vars = []
        self.extra_vars = {}
        self._build_ui()

    # ---- atalhos
    def log(self, msg):
        self.app.log(msg)

    def ui(self, fn, *args):
        self.app.ui(fn, *args)

    def add_result(self, rid, status, title, detail=""):
        self.ui(self._upsert_result, rid, status, title, detail)

    def connected(self):
        return False

    # ---- interface
    def _build_ui(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=16, height=16, highlightthickness=0)
        self.dot.pack(side="left")
        self.dot_id = self.dot.create_oval(2, 2, 14, 14, fill="#9e9e9e", outline="")
        self.status_var = tk.StringVar(value="Aguardando…")
        ttk.Label(top, textvariable=self.status_var, font=("Segoe UI", 11, "bold")).pack(side="left", padx=6)
        ttk.Button(top, text="Ver terminal", command=self.app.show_terminal).pack(side="right", padx=3)
        ub = ttk.Button(top, text="Atualizações", command=self.app.on_update_button)
        ub.pack(side="right", padx=3)
        self.app.update_buttons.append(ub)
        ttk.Button(top, text="Exportar relatório", command=self.export_report).pack(side="right", padx=3)
        ttk.Button(top, text="Como conectar",
                   command=lambda: messagebox.showinfo("Como conectar", self.AJUDA)).pack(side="right", padx=3)
        self.action_buttons = []
        for text, cmd in reversed(self.actions()):
            b = ttk.Button(top, text=text, command=cmd)
            b.pack(side="right", padx=3)
            self.action_buttons.append(b)

        bar = ttk.Frame(self, padding=(10, 0))
        bar.pack(fill="x")
        self.summary_var = tk.StringVar(value="Conecte o aparelho e clique em Varrer.")
        self.summary_lbl = tk.Label(bar, textvariable=self.summary_var, font=("Segoe UI", 10), anchor="w")
        self.summary_lbl.pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=160)

        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=10, pady=8)

        left = ttk.Frame(pw)
        pw.add(left, weight=3)
        self.tree = ttk.Treeview(left, columns=("status", "item"), show="headings", selectmode="browse")
        self.tree.heading("status", text="Situação")
        self.tree.heading("item", text="Verificação")
        self.tree.column("status", width=110, stretch=False)
        self.tree.column("item", width=480, stretch=True)
        for st, color in STATUS_COLOR.items():
            self.tree.tag_configure(st, foreground=color)
        ysb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        ttk.Label(left, text="Detalhes do item selecionado:").grid(row=1, column=0, sticky="w", pady=(8, 2))
        self.detail = tk.Text(left, height=9, wrap="word", font=("Segoe UI", 10), relief="solid", borderwidth=1)
        self.detail.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.detail.configure(state="disabled")
        left.rowconfigure(0, weight=3)
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        # painel da direita com rolagem (cabe em telas menores)
        outer = ttk.Frame(pw)
        pw.add(outer, weight=1)
        bg = ttk.Style().lookup("TFrame", "background") or self.winfo_toplevel().cget("bg")
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, width=450, background=bg)
        vsb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        right = ttk.Frame(canvas, padding=(8, 0, 4, 0))
        win = canvas.create_window((0, 0), window=right, anchor="nw")
        right.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        def _wheel(e):
            if canvas.bbox("all") and canvas.bbox("all")[3] > canvas.winfo_height():
                step = -1 if (getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4) else 1
                canvas.yview_scroll(step * 3, "units")

        def _bind(_e):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.bind_all(seq, _wheel)

        def _unbind(_e):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.unbind_all(seq)

        outer.bind("<Enter>", _bind)
        outer.bind("<Leave>", _unbind)

        fi = ttk.LabelFrame(right, text=" IMEI ", padding=8)
        fi.pack(fill="x")
        self.imei_vars = []
        row = 0
        for i in range(2):
            ttk.Label(fi, text=f"IMEI {i + 1}:").grid(row=row, column=0, sticky="w")
            v = tk.StringVar()
            ttk.Entry(fi, textvariable=v, width=19, font=("Consolas", 11)).grid(row=row, column=1, padx=4, pady=2)
            ttk.Button(fi, text="Copiar", width=7, command=lambda v=v: self.copy(digits(v.get()), "IMEI")).grid(row=row, column=2)
            s = tk.StringVar()
            lbl = tk.Label(fi, textvariable=s, font=("Segoe UI", 9))
            lbl.grid(row=row, column=3, sticky="w", padx=4)
            v.trace_add("write", lambda *_a, v=v, s=s, lbl=lbl: self._imei_edited(v, s, lbl))
            self.imei_vars.append(v)
            row += 1
        for key, label, copiavel in self.EXTRA_FIELDS:
            ttk.Label(fi, text=label).grid(row=row, column=0, sticky="w")
            v = tk.StringVar()
            ttk.Entry(fi, textvariable=v, width=19, font=("Consolas", 11)).grid(row=row, column=1, padx=4, pady=2)
            if copiavel:
                ttk.Button(fi, text="Copiar", width=7, command=lambda v=v, l=label: self.copy(v.get().strip(), l.rstrip(":"))).grid(row=row, column=2)
            v.trace_add("write", lambda *_a, k=key: self._extra_edited(k))
            self.extra_vars[key] = v
            row += 1
        ttk.Label(fi, text=self.imei_hint(), font=("Segoe UI", 8), foreground="#555",
                  wraplength=340).grid(row=row, column=0, columnspan=4, sticky="w", pady=(4, 0))

        fs = ttk.LabelFrame(right, text=" Consultas online (no navegador) ", padding=8)
        fs.pack(fill="x", pady=8)
        for idx, site in enumerate(self.SITES):
            f = ttk.Frame(fs)
            f.pack(fill="x", pady=(0 if idx == 0 else 8, 0))
            ttk.Label(f, text=site["nome"], font=("Segoe UI", 10, "bold")).pack(anchor="w")
            ttk.Label(f, text=site["nota"], font=("Segoe UI", 8), foreground="#555", wraplength=340).pack(anchor="w")
            b = ttk.Frame(f)
            b.pack(fill="x", pady=3)
            ttk.Button(b, text="Copiar link", command=lambda u=site["url"]: self.copy(u, "Link")).pack(side="left")
            ttk.Button(b, text="Abrir no navegador", command=lambda u=site["url"]: webbrowser.open(u)).pack(side="left", padx=4)
            opcoes = SITE_OPCOES_APPLE if site is SITE_APPLE else SITE_OPCOES
            v = tk.StringVar(value=opcoes[0])
            cb = ttk.Combobox(b, textvariable=v, values=opcoes, state="readonly", width=21)
            cb.pack(side="left", padx=4)
            cb.bind("<<ComboboxSelected>>", lambda _e, s=site, v=v: self._site_changed(s, v.get()))
            self.site_vars[site["key"]] = v

        fc = ttk.LabelFrame(right, text=" Conferência manual ", padding=8)
        fc.pack(fill="x")
        for item in self.CHECKLIST:
            v = tk.BooleanVar()
            ttk.Checkbutton(fc, text=item, variable=v).pack(anchor="w")
            self.check_vars.append((item, v))

        self._update_buttons()

    def actions(self):
        return []

    def _extra_edited(self, key):
        pass

    def imei_hint(self):
        return ""

    def copy(self, text, what="Texto"):
        if not text:
            return
        self.app.copy(text)
        self.summary_var.set(f"{what} copiado: {text}")
        self.summary_lbl.configure(fg="black")

    def _set_dot(self, color):
        self.dot.itemconfigure(self.dot_id, fill=color)

    def can_act(self):
        return False

    def _update_buttons(self):
        st = "normal" if (self.can_act() and not self.busy) else "disabled"
        for b in self.action_buttons:
            b.configure(state=st)

    def _set_busy(self, flag, text=None):
        self.busy = flag
        if flag:
            self.progress.pack(side="right")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.pack_forget()
        if text:
            self.summary_var.set(text)
            self.summary_lbl.configure(fg="black")
        self._update_buttons()

    # ---- resultados
    def _upsert_result(self, rid, status, title, detail):
        if rid in self.results:
            self.results[rid].update(status=status, title=title, detail=detail)
            self.tree.item(rid, values=(STATUS_LABEL[status], title), tags=(status,))
        else:
            self.res_seq += 1
            self.results[rid] = dict(status=status, title=title, detail=detail, seq=self.res_seq)
            self.tree.insert("", "end", iid=rid, values=(STATUS_LABEL[status], title), tags=(status,))
        sel = self.tree.selection()
        if sel and sel[0] == rid:
            self._show_detail(rid)
        self._update_summary()

    def _remove_result(self, rid):
        if rid in self.results:
            del self.results[rid]
            self.tree.delete(rid)
            self._update_summary()

    def _clear_results(self, keep_prefix=("site:",)):
        for rid in list(self.results):
            if not rid.startswith(keep_prefix):
                self._remove_result(rid)
        self._show_detail(None)

    def _reset_device_state(self):
        self._clear_results()
        self.imei_sources.clear()
        self.device_info = {}
        for v in self.imei_vars:
            v.set("")
        for v in self.extra_vars.values():
            v.set("")

    def _resort(self):
        items = sorted(self.results.items(), key=lambda kv: (SEVERITY_ORDER[kv[1]["status"]], kv[1]["seq"]))
        for i, (rid, _d) in enumerate(items):
            self.tree.move(rid, "", i)

    def _update_summary(self):
        if self.busy or not self.results:
            return
        n_bad = sum(1 for d in self.results.values() if d["status"] == BAD)
        n_warn = sum(1 for d in self.results.values() if d["status"] == WARN)
        if n_bad:
            txt, color = f"✖  {n_bad} alerta(s) e {n_warn} ponto(s) de atenção — veja os itens em vermelho.", STATUS_COLOR[BAD]
        elif n_warn:
            txt, color = f"▲  Nenhum alerta, mas {n_warn} ponto(s) de atenção.", STATUS_COLOR[WARN]
        else:
            txt, color = "✔  Nenhum problema encontrado nas verificações feitas.", STATUS_COLOR[OK]
        self.summary_var.set(txt)
        self.summary_lbl.configure(fg=color)

    def _on_select(self, _e=None):
        sel = self.tree.selection()
        self._show_detail(sel[0] if sel else None)

    def _show_detail(self, rid):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        if rid and rid in self.results:
            d = self.results[rid]
            self.detail.insert("end", d["title"] + "\n\n" + (d["detail"] or ""))
        self.detail.configure(state="disabled")

    def _finish_scan(self):
        self._set_busy(False)
        self._resort()
        self._update_summary()
        kids = self.tree.get_children()
        if kids and not self.tree.selection():
            self.tree.selection_set(kids[0])

    def _site_changed(self, site, value):
        rid = "site:" + site["key"]
        status_map = SITE_STATUS_APPLE if site is SITE_APPLE else SITE_STATUS
        if value not in status_map:
            self._remove_result(rid)
            return
        status = status_map[value]
        if site is SITE_APPLE:
            detail = {OK: "O site da Apple mostrou o mesmo modelo do aparelho para o nº de série.",
                      BAD: "O site da Apple mostrou OUTRO modelo para o nº de série: carcaça ou placa trocada, ou "
                           "nº de série adulterado. Não compre.",
                      WARN: "Não foi possível concluir esta consulta."}[status]
        else:
            detail = {OK: "Consulta feita manualmente no site oficial: sem registro de restrição para o IMEI informado.",
                      BAD: "O site oficial indicou restrição (roubo, furto, extravio ou outra irregularidade). Não compre.",
                      WARN: "Não foi possível concluir esta consulta. Tente de novo antes de fechar negócio."}[status]
            imeis = [digits(v.get()) for v in self.imei_vars if digits(v.get())]
            if imeis:
                detail += "\nIMEI(s) no programa: " + ", ".join(imeis)
        self._upsert_result(rid, status, f"{site['nome']}: {value}", detail)
        self._resort()

    # ---- IMEI (comum às duas plataformas)
    def _imei_edited(self, var, svar, lbl):
        s = digits(var.get())
        if not s:
            svar.set("")
        elif imei_valido(s):
            svar.set("✔ válido")
            lbl.configure(fg=STATUS_COLOR[OK])
        else:
            svar.set("✖ inválido" if len(s) == 15 else f"{len(s)}/15 dígitos")
            lbl.configure(fg=STATUS_COLOR[BAD])
        if not getattr(self, "_filling", False):
            self._evaluate_imeis()

    def _register_imeis(self, imeis, source):
        for im in imeis:
            srcs = self.imei_sources.setdefault(im, [])
            if source not in srcs:
                srcs.append(source)
        prefer = self.preferred_imei_source()
        ordered = [im for im, s in self.imei_sources.items() if prefer in s]
        ordered += [im for im in self.imei_sources if im not in ordered]
        self._filling = True
        try:
            for i, var in enumerate(self.imei_vars):
                if i < len(ordered):
                    var.set(ordered[i])
        finally:
            self._filling = False
        self.compare_imei_sources()
        self._evaluate_imeis()

    def preferred_imei_source(self):
        return ""

    def compare_imei_sources(self):
        pass

    def current_imeis(self):
        vals = []
        for v in self.imei_vars:
            s = digits(v.get())
            if imei_valido(s) and s not in vals:
                vals.append(s)
        for s in self.imei_sources:
            if s not in vals:
                vals.append(s)
        return vals

    def model_for_tac(self):
        """(marcas do aparelho, código/nome do modelo, nome para exibir) ou None se ainda não se sabe."""
        return None

    def tac_verdict(self, spec_brand, spec, dev):
        brands, model_code, _shown = dev
        return tac_model_verdict(spec_brand, spec, brands, model_code)

    def _evaluate_imeis(self):
        vals = self.current_imeis()
        # 1) IMEI 1 × IMEI 2: mesmo código de modelo (TAC)?
        if len(vals) >= 2:
            tacs = sorted({s[:8] for s in vals})
            lista = "\n".join(f"• {s}  (TAC {s[:8]})" for s in vals)
            if len(tacs) > 1:
                self._upsert_result("imei_tac_par", WARN, "Os IMEIs têm códigos de modelo (TAC) diferentes",
                                    lista + "\n\nNum aparelho original, os IMEIs costumam começar pelos mesmos 8 "
                                    "dígitos, que identificam o modelo. Códigos diferentes podem indicar que um dos "
                                    "IMEIs foi regravado (ou que um número foi digitado errado). Confira com o *#06#.")
            else:
                self._upsert_result("imei_tac_par", OK, "Os IMEIs têm o mesmo código de modelo (TAC)", lista)
        else:
            self._remove_result("imei_tac_par")
        # 2) TAC × modelo do aparelho
        dev = self.model_for_tac()
        if not vals or not dev or not self.app.tac_path:
            return
        tacs = []
        for s in vals:
            if s[:8] not in tacs:
                tacs.append(s[:8])
        self.app.tac_get(tacs, self._tac_ready)

    def _tac_ready(self):
        vals = self.current_imeis()
        dev = self.model_for_tac()
        if not vals or not dev:
            return
        lines, worst, unknown = [], OK, 0
        for s in vals:
            hit = self.app.tac_cache.get(s[:8])
            if not hit:
                unknown += 1
                lines.append(f"• {s}: código de modelo não está na base")
                continue
            st, why = self.tac_verdict(hit[0], hit[1], dev)
            lines.append(f"• {s}: {hit[1]} → {why}")
            if SEVERITY_ORDER[st] < SEVERITY_ORDER[worst]:
                worst = st
        if unknown == len(vals):
            self._upsert_result("imei_tac_modelo", INFO, "IMEI × modelo: código não encontrado na base",
                                "\n".join(lines) + "\n\nA base TAC não conhece este código (modelo muito novo ou "
                                "raro). Isso não é sinal de problema.")
            return
        titles = {OK: "IMEI corresponde ao modelo do aparelho",
                  WARN: "IMEI indica outro modelo — confira",
                  BAD: "IMEI pertence a outro aparelho (marca diferente)"}
        detail = (f"Aparelho: {dev[2]}\n\n" + "\n".join(lines) +
                  "\n\nOs 8 primeiros dígitos do IMEI (TAC) identificam o modelo. IMEI de outro modelo é sinal "
                  "clássico de IMEI adulterado (clonado de outro aparelho). A base pode ter nomes diferentes para "
                  "o mesmo modelo, então em caso de “Atenção” confira o nome com calma.")
        self._upsert_result("imei_tac_modelo", worst, titles[worst], detail)
        self._resort()

    # ---- relatório
    def export_report(self):
        if not self.results:
            messagebox.showinfo("Relatório", "Faça a varredura antes de exportar.")
            return
        model = (self.device_info.get("Modelo") or "aparelho").replace(" ", "_").replace("/", "-")
        default = f"CheckCel_{model}_{datetime.datetime.now():%Y-%m-%d_%H%M}.txt"
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile=default,
                                            filetypes=[("Texto", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.build_report())
        self.summary_var.set(f"Relatório salvo em {path}")

    def build_report(self):
        L = [f"{APP_NAME} {VERSION} — relatório de verificação de procedência ({self.PLATFORM})",
             f"Data: {datetime.datetime.now():%d/%m/%Y %H:%M}", "", "== Aparelho"]
        L += [f"  {k}: {v}" for k, v in self.device_info.items()] or ["  (sem dados)"]
        n_bad = sum(1 for d in self.results.values() if d["status"] == BAD)
        n_warn = sum(1 for d in self.results.values() if d["status"] == WARN)
        L += ["", f"== Resultado: {n_bad} alerta(s), {n_warn} ponto(s) de atenção", ""]
        for d in sorted(self.results.values(), key=lambda d: (SEVERITY_ORDER[d["status"]], d["seq"])):
            L.append(f"[{STATUS_REPORT[d['status']]}] {d['title']}")
            if d["detail"]:
                L += ["      " + l if l else "" for l in d["detail"].splitlines()]
            L.append("")
        L.append("== IMEI")
        for i, v in enumerate(self.imei_vars):
            im = digits(v.get())
            if im:
                val = "válido" if imei_valido(im) else "INVÁLIDO"
                fontes = ", ".join(self.imei_sources.get(im, ["digitado"]))
                L.append(f"  IMEI {i + 1}: {im} ({val}; fonte: {fontes})")
        for key, label, _c in self.EXTRA_FIELDS:
            if self.extra_vars[key].get().strip():
                L.append(f"  {label} {self.extra_vars[key].get().strip()}")
        L += ["", "== Consultas online"]
        for s in self.SITES:
            L.append(f"  {s['nome']}: {self.site_vars[s['key']].get()}  ({s['url']})")
        L += ["", "== Conferência manual"]
        for item, v in self.check_vars:
            L.append(f"  [{'x' if v.get() else ' '}] {item}")
        L += ["", "Observação: nenhuma verificação garante 100% a procedência. Travas podem ficar inativas e "
              "aparecer depois; as consultas oficiais refletem só o que foi registrado."]
        return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# Android (ADB)
# ---------------------------------------------------------------------------


class AndroidPanel(CheckPanel):
    PLATFORM = "Android"
    SITES = [SITE_CELULAR_SEGURO, SITE_ANATEL]
    CHECKLIST = CHECKLIST_ANDROID
    AJUDA = AJUDA_ANDROID

    def __init__(self, app, parent):
        self.adb = find_adb()
        self.serial = None
        self.dev_state = None
        self.dev_model = ""
        self.props = {}
        super().__init__(app, parent)

    def actions(self):
        return [("▶  Varrer", self.scan), ("Ler IMEI pela tela", self.read_imei_screen)]

    def imei_hint(self):
        return "Disque *#06# no celular para conferir. Aparelho dual SIM tem 2 IMEIs."

    def can_act(self):
        return self.dev_state == "device"

    def connected(self):
        return self.dev_state == "device"

    def preferred_imei_source(self):
        return "tela *#06#"

    def model_for_tac(self):
        p = self.props
        if not p:
            return None
        brands = [p.get("ro.product.manufacturer", ""), p.get("ro.product.brand", "")]
        model = p.get("ro.product.model", "")
        return brands, model, f"{p.get('ro.product.manufacturer', '').capitalize()} {model}"

    # ---- adb
    def adb_cmd(self, args, timeout=30, log_output=True, serial=True, quiet=False):
        if not self.adb:
            raise RuntimeError("adb não encontrado")
        cmd = [self.adb]
        if serial and self.serial:
            cmd += ["-s", self.serial]
        cmd += args
        if not quiet:
            self.log("$ adb " + " ".join(cmd[1:]))
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=timeout,
                               creationflags=CREATE_NO_WINDOW)
            out = p.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
        except subprocess.TimeoutExpired:
            if not quiet:
                self.log("    [tempo esgotado]")
            return ""
        out = "\n".join(l for l in out.splitlines() if not l.startswith("* daemon"))
        if not quiet:
            if log_output:
                self.log(indent(mask_emails(out)))
            else:
                self.log(f"    [{len(out.splitlines())} linhas — omitidas do log]")
        return out

    def sh(self, command, **kw):
        return self.adb_cmd(["shell", command], **kw)

    def startup(self):
        self.log(f"adb: {self.adb or 'não encontrado'}")
        if not self.adb:
            self.status_var.set("adb não encontrado")
            url = PLATFORM_TOOLS_URL.get(sys.platform if sys.platform in PLATFORM_TOOLS_URL else "linux")
            if messagebox.askyesno(
                    "adb não encontrado",
                    "Para verificar celulares Android, o programa precisa do adb (Android Platform Tools, do "
                    f"Google).\n\nBaixar agora (~7 MB) para:\n{os.path.join(data_dir(), 'platform-tools')} ?"):
                self._set_busy(True, "Baixando o adb…")
                threading.Thread(target=self._download_adb, args=(url,), daemon=True).start()
            else:
                self.status_var.set("Sem adb — coloque a pasta platform-tools ao lado do programa")
            return
        self._poll()

    def _download_adb(self, url):
        try:
            dest = data_dir()
            os.makedirs(dest, exist_ok=True)
            zpath = os.path.join(dest, "platform-tools.zip")
            self.log(f"Baixando {url}")
            with urllib.request.urlopen(url, timeout=120) as resp, open(zpath, "wb") as f:
                shutil.copyfileobj(resp, f)
            with zipfile.ZipFile(zpath) as z:
                z.extractall(dest)
            os.remove(zpath)
            exe = os.path.join(dest, "platform-tools", adb_exe_name())
            if os.name != "nt":
                os.chmod(exe, 0o755)
            self.adb = exe
            self.log(f"adb instalado em {exe}")
            self.ui(self._set_busy, False, "adb pronto. Conecte o celular.")
            self.ui(self._poll)
        except Exception as e:
            self.log("Falha ao baixar o adb:\n" + traceback.format_exc())
            self.ui(self._set_busy, False, "Falha ao baixar o adb — veja o terminal.")
            self.ui(messagebox.showerror, "Erro", f"Não consegui baixar o adb:\n{e}")

    def _poll(self):
        if getattr(self, "_poll_started", False):
            return
        self._poll_started = True
        self._poll_tick()

    def _poll_tick(self):
        if self.adb and not self.busy and not self.polling:
            self.polling = True
            threading.Thread(target=self._poll_worker, daemon=True).start()
        self.after(2500, self._poll_tick)

    def _poll_worker(self):
        try:
            out = self.adb_cmd(["devices", "-l"], timeout=20, serial=False, quiet=True)
            self.ui(self._apply_devices, parse_devices(out))
        except Exception:
            self.log("Erro ao listar aparelhos Android:\n" + traceback.format_exc())
        finally:
            self.polling = False

    def _apply_devices(self, devs):
        if self.busy:
            return
        pick = next((d for d in devs if d["state"] == "device"), devs[0] if devs else None)
        new_state = pick["state"] if pick else None
        new_serial = pick["serial"] if pick else None
        if (new_state, new_serial) != (self.dev_state, self.serial):
            self.log(f"Android: {new_serial or '-'} estado: {new_state or 'nenhum'}")
            if new_serial and self.serial and new_serial != self.serial:
                self._reset_device_state()
                self.props = {}
            if new_state == "device":
                self.app.focus_panel(self)
        self.dev_state, self.serial = new_state, new_serial
        self.dev_model = (pick or {}).get("model", "").replace("_", " ")
        extra = f"  (+{len(devs) - 1} outro(s) conectado(s))" if len(devs) > 1 else ""
        if not pick:
            self.status_var.set("Nenhum Android conectado — clique em “Como conectar”")
            self._set_dot("#9e9e9e")
        elif new_state == "device":
            self.status_var.set(f"Conectado: {self.dev_model or 'Android'}  ({new_serial}){extra}")
            self._set_dot(STATUS_COLOR[OK])
        elif new_state == "unauthorized":
            self.status_var.set("Toque em “Permitir” no aviso de depuração USB do celular")
            self._set_dot(STATUS_COLOR[WARN])
        elif new_state == "offline":
            self.status_var.set("Celular offline — desconecte e conecte o cabo de novo")
            self._set_dot(STATUS_COLOR[WARN])
        else:
            self.status_var.set(f"Celular em estado “{new_state}”")
            self._set_dot(STATUS_COLOR[WARN])
        self._update_buttons()

    def shutdown(self):
        try:
            a = os.path.abspath(self.adb) if self.adb else ""
            if a and (a.startswith(os.path.abspath(data_dir())) or a.startswith(os.path.abspath(app_dir()))):
                subprocess.run([self.adb, "kill-server"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5, creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass

    # ---- varredura
    def scan(self):
        if self.busy or self.dev_state != "device":
            return
        self._set_busy(True, "Varrendo o aparelho…")
        self._clear_results()
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        self.log("===== Início da varredura (Android) =====")
        steps = [self._chk_info, self._chk_policy, self._chk_packages, self._chk_power_apps, self._chk_knox,
                 self._chk_integrity, self._chk_modem, self._chk_firmware, self._chk_reset, self._chk_accounts,
                 self._chk_battery, self._chk_imei_adb]
        for st in steps:
            try:
                st()
            except Exception as e:
                self.log(f"ERRO em {st.__name__}:\n{traceback.format_exc()}")
                self.add_result("erro:" + st.__name__, WARN, f"Falha numa verificação ({st.__name__})",
                                f"{e}\n\nAbra o terminal, copie o log e me envie.")
        self.log("===== Fim da varredura =====")
        self.ui(self._finish_scan)

    def _chk_info(self):
        out = self.sh("getprop", log_output=False)
        p = parse_getprop(out)
        if not p:
            raise RuntimeError("getprop não retornou nada — o aparelho respondeu ao adb?")
        self.props = p
        keys = ["ro.product.manufacturer", "ro.product.brand", "ro.product.model", "ro.product.name",
                "ro.build.version.release", "ro.build.version.sdk", "ro.build.version.security_patch",
                "ro.build.fingerprint", "ro.build.type", "ro.build.tags", "ro.boot.verifiedbootstate",
                "ro.boot.flash.locked", "ro.boot.vbmeta.device_state", "ro.debuggable", "ro.boot.warranty_bit",
                "ro.serialno", "ro.csc.sales_code", "ro.boot.carrierid", "gsm.version.baseband", "ro.carrier",
                "ro.miui.region", "ro.product.mod_device", "ro.product.locale"]
        self.log("    Propriedades relevantes:\n" + "\n".join(f"      {k} = {p.get(k, '')}" for k in keys if k in p))
        kg = {k: v for k, v in p.items() if re.search(r"(^|[._])kg([._]|$)", k, re.I)}
        if kg:
            self.log("    Propriedades Knox Guard:\n" + "\n".join(f"      {k} = {v}" for k, v in kg.items()))
        man = p.get("ro.product.manufacturer", "?").capitalize()
        model = p.get("ro.product.model", "?")
        self.device_info = {
            "Fabricante": man, "Modelo": model,
            "Android": f"{p.get('ro.build.version.release', '?')} (SDK {p.get('ro.build.version.sdk', '?')})",
            "Patch de segurança": p.get("ro.build.version.security_patch", "?"),
            "Nº de série": p.get("ro.serialno") or self.serial or "?",
            "Build": p.get("ro.build.fingerprint", "?"),
        }
        detail = "\n".join(f"{k}: {v}" for k, v in self.device_info.items())
        detail += "\n\nConfira se o modelo bate com o anunciado, com a caixa e com a nota fiscal."
        self.add_result("info", INFO, f"Aparelho: {man} {model}, Android {p.get('ro.build.version.release', '?')}", detail)

    def _chk_policy(self):
        out = self.sh("dumpsys device_policy")
        if not out.strip() or "Can't find service" in out:
            self.add_result("policy", WARN, "Não foi possível ler o gerenciamento remoto",
                            "O comando dumpsys device_policy não respondeu. Veja o terminal.")
            return
        pol = parse_device_policy(out)
        self.log(f"    -> {pol}")
        do, po = pol["device_owner"], pol["profile_owner"]
        restr = ", ".join(pol["restricoes"]) if pol["restricoes"] else "nenhuma"
        if do:
            descs = []
            for pkg in do:
                m = catalog_match(pkg)
                descs.append(f"• {pkg}" + (f" — {m[1]}" if m else ""))
            fin = " Há indicação de aparelho FINANCIADO." if pol["financiado"] else ""
            self.add_result("policy", BAD, "Aparelho gerenciado remotamente (device owner)",
                            "Um app controla o aparelho como “dono” (empresa ou financeira). Ele pode travar, "
                            "apagar ou bloquear o celular a qualquer momento, inclusive depois de você comprar." + fin +
                            "\n\nApp(s) dono(s):\n" + "\n".join(descs) +
                            f"\n\nRestrições impostas: {restr}"
                            "\n\nSó compre se o vendedor provar que quitou/desvinculou (e o reset de fábrica remover isso).")
        elif pol["financiado"]:
            self.add_result("policy", BAD, "Indicação de aparelho financiado no gerenciamento",
                            "O relatório do sistema menciona aparelho financiado, mesmo sem device owner ativo. "
                            "Veja o log no terminal.")
        elif po:
            self.add_result("policy", WARN, "Perfil de trabalho / gerenciamento parcial (profile owner)",
                            "Há um perfil gerenciado por: " + ", ".join(po) +
                            ". Normalmente é perfil de trabalho de uma empresa. Peça para o vendedor removê-lo."
                            f"\n\nRestrições: {restr}")
        else:
            self.add_result("policy", OK, "Sem gerenciamento remoto (nenhum device owner)",
                            "Nenhum app de empresa ou financeira está registrado como dono do aparelho."
                            f"\n\nRestrições encontradas: {restr}")
        if "no_factory_reset" in pol["restricoes"] and not do:
            self.add_result("policy_restr", WARN, "Reset de fábrica bloqueado por política",
                            "A restrição no_factory_reset está presente. Isso é típico de gerenciamento "
                            "corporativo ou de financeira.")
        for pkg in pol["admins"]:
            m = catalog_match(pkg)
            rid = "admin:" + pkg
            if m and m[2] == BAD:
                self.add_result(rid, BAD, f"Admin de dispositivo de financeira: {pkg}", m[1])
            elif pkg in BENIGN_ADMIN_PKGS:
                self.add_result(rid, OK, f"Admin de dispositivo comum: {pkg}",
                                "Normalmente é o “Encontre meu dispositivo” ou similar. Inofensivo, mas o "
                                "vendedor deve sair da conta antes da venda.")
            elif m:
                self.add_result(rid, m[2] if m[2] != INFO else WARN, f"Admin de dispositivo: {pkg}", m[1])
            else:
                self.add_result(rid, WARN, f"Admin de dispositivo desconhecido: {pkg}",
                                "Este app tem poderes de administrador (pode bloquear a tela ou apagar dados). "
                                "Pesquise o nome do pacote e peça ao vendedor para removê-lo.")

    def _chk_packages(self):
        default = set(parse_pkgs(self.sh("pm list packages", log_output=False)))
        allp = set(parse_pkgs(self.sh("pm list packages -u", log_output=False))) | default
        disabled = set(parse_pkgs(self.sh("pm list packages -d", log_output=False)))
        if not allp:
            self.add_result("pkgs", WARN, "Não foi possível listar os apps", "Veja o terminal.")
            return
        self.log(f"    {len(allp)} pacotes no total, {len(disabled)} desativados")
        n_problem = 0
        dlc_present = False
        for pkg in sorted(allp):
            m = catalog_match(pkg)
            if not m:
                continue
            cat, desc, sev = m
            if pkg == "com.google.android.devicelockcontroller":
                dlc_present = True
            if pkg not in default:
                estado = "desinstalado para o usuário (resto do sistema)"
            elif pkg in disabled:
                estado = "desativado"
            else:
                estado = "ativo"
            if sev == BAD and estado != "ativo":
                sev = WARN
            if sev in (BAD, WARN):
                n_problem += 1
            self.log(f"    encontrado: {pkg} [{cat}] {estado}")
            titulo = (f"Componente de fábrica ligado a travas: {pkg}" if sev == INFO
                      else f"{PKG_CAT_NOME.get(cat, 'App')}: {pkg}")
            self.add_result("pkg:" + pkg, sev, titulo, f"{desc}\n\nSituação do app: {estado}.")
        if dlc_present:
            self.sh("dumpsys device_lock")
        if n_problem == 0:
            self.add_result("pkgs", OK, "Nenhum app de financeira, gerenciamento, acesso remoto ou root",
                            f"{len(allp)} pacotes conferidos contra a lista de apps conhecidos. "
                            "Travas gravadas no firmware podem não aparecer como app — por isso as outras verificações.")

    def _chk_power_apps(self):
        def comps(s):
            s = s.strip()
            if not s or s == "null":
                return []
            out = []
            for c in s.split(":"):
                pkg = c.split("/")[0].strip()
                if pkg and pkg not in out:
                    out.append(pkg)
            return out

        acc = comps(self.sh("settings get secure enabled_accessibility_services"))
        notif = comps(self.sh("settings get secure enabled_notification_listeners"))
        installers = parse_installers(self.sh("pm list packages -3 -i", log_output=False))
        sideload = sorted(p for p, i in installers.items() if i not in KNOWN_STORES)
        self.log(f"    acessibilidade: {acc}\n    leitores de notificação: {notif}\n"
                 f"    {len(installers)} apps de terceiros, {len(sideload)} fora de loja oficial: {sideload}")
        flagged = 0
        for pkg in acc:
            if pkg.startswith(BENIGN_ACCESSIBILITY_PREFIXES):
                continue
            flagged += 1
            origem = "instalado FORA da loja oficial" if pkg in sideload else (
                "instalado pela loja" if pkg in installers else "app do sistema")
            self.add_result("acc:" + pkg, WARN, f"App com acesso de acessibilidade: {pkg}",
                            "A acessibilidade permite ler tudo o que aparece na tela e tocar sozinho. É usada por "
                            "apps de acesso remoto, espionagem e golpes. Pergunte o que é e peça para remover/desativar "
                            f"antes da compra.\n\nOrigem: {origem}.")
        for pkg in notif:
            if pkg in sideload:
                flagged += 1
                self.add_result("notif:" + pkg, WARN, f"App fora da loja lendo notificações: {pkg}",
                                "Este app foi instalado fora da loja oficial e lê todas as notificações (mensagens, "
                                "códigos de banco). Peça para remover.")
        if sideload:
            lista = "\n".join(f"• {p}  (instalador: {installers[p]})" for p in sideload[:40])
            if len(sideload) > 40:
                lista += f"\n… e mais {len(sideload) - 40}"
            self.add_result("sideload", INFO, f"{len(sideload)} app(s) instalado(s) fora da loja oficial",
                            "Não é necessariamente problema, mas apps de trava, espionagem e acesso remoto "
                            "costumam ser instalados assim. Num aparelho que será resetado, tudo isso some.\n\n" + lista)
        if not flagged and not sideload:
            self.add_result("power_apps", OK, "Nenhum app suspeito com poderes especiais",
                            "Nenhum serviço de acessibilidade incomum e nenhum app instalado fora da loja oficial.")

    def _chk_knox(self):
        p = self.props
        is_samsung = p.get("ro.product.manufacturer", "").lower() == "samsung"
        kg = {k: v for k, v in p.items() if re.search(r"(^|[._])kg([._]|$)", k, re.I)}
        if not is_samsung and not kg:
            return
        state = next((v for k, v in kg.items() if "state" in k.lower()), None)
        listagem = "\n".join(f"{k} = {v}" for k, v in kg.items()) or "(nenhuma propriedade exposta)"
        if state is None:
            self.add_result("knox", INFO, "Knox Guard: estado não exposto neste modelo",
                            "Não deu para ler o estado da trava Knox Guard pelo ADB. Se quiser ter certeza, "
                            "veja a linha “KG STATE” no modo download do Samsung.\n\n" + listagem)
            return
        s = state.strip().lower()
        if s in ("active", "locked"):
            self.add_result("knox", BAD, f"Knox Guard ATIVO (estado: {state})",
                            "O aparelho está inscrito no Knox Guard, usado por financeiras e operadoras para "
                            "travar o celular remotamente. Não compre sem a liberação da financeira.\n\n" + listagem)
        elif s in ("completed", "normal", "checking"):
            self.add_result("knox", OK, f"Knox Guard sem trava ativa (estado: {state})",
                            "“Completed” significa que um financiamento foi quitado/liberado; “Checking”/“Normal”, "
                            "que não há trava.\n\n" + listagem)
        else:
            self.add_result("knox", WARN, f"Knox Guard em estado incomum: {state}",
                            "Estado desconhecido para o programa. Pesquise o valor ou me envie o log.\n\n" + listagem)

    def _chk_integrity(self):
        p = self.props
        vbs = p.get("ro.boot.verifiedbootstate", "")
        flash = p.get("ro.boot.flash.locked", "")
        vbm = p.get("ro.boot.vbmeta.device_state", "")
        tags = p.get("ro.build.tags", "")
        btype = p.get("ro.build.type", "")
        warranty = p.get("ro.boot.warranty_bit", "")
        problems, status = [], OK

        def bump(st):
            nonlocal status
            if SEVERITY_ORDER[st] < SEVERITY_ORDER[status]:
                status = st

        if vbs == "red":
            problems.append("Verified Boot VERMELHO: sistema corrompido ou adulterado.")
            bump(BAD)
        if vbs == "orange" or flash == "0" or vbm == "unlocked":
            problems.append("Bootloader desbloqueado: o sistema pode ter sido modificado "
                            "(comum em aparelhos com IMEI adulterado, mas também em aparelhos de entusiastas).")
            bump(WARN)
        if vbs == "yellow":
            problems.append("Verified Boot AMARELO: sistema assinado com chave própria (ROM personalizada).")
            bump(WARN)
        if "test-keys" in tags:
            problems.append("Build assinado com test-keys (ROM não oficial).")
            bump(WARN)
        if btype and btype != "user":
            problems.append(f"Build do tipo “{btype}” (não é de fábrica).")
            bump(WARN)
        if warranty == "1":
            problems.append("Knox violado (warranty bit = 1): o aparelho já teve root ou sistema modificado.")
            bump(WARN)
        out = self.sh("which su 2>/dev/null; ls /system/bin/su /system/xbin/su /sbin/su /su/bin/su /vendor/bin/su 2>/dev/null")
        su_paths = sorted(set(re.findall(r"^(/\S*/su)\s*$", out, re.M)))
        if su_paths:
            problems.append("Binário de root encontrado: " + ", ".join(su_paths))
            bump(WARN)
        valores = (f"verifiedbootstate = {vbs or '?'}\nflash.locked = {flash or '?'}\n"
                   f"vbmeta.device_state = {vbm or '?'}\nbuild.tags = {tags or '?'}\nbuild.type = {btype or '?'}"
                   + (f"\nwarranty_bit = {warranty}" if warranty else ""))
        if problems:
            self.add_result("integrity", status, "Sistema modificado ou desbloqueado",
                            "\n".join("• " + x for x in problems) + "\n\n" + valores)
        else:
            self.add_result("integrity", OK, "Sistema original (bootloader travado, sem root)", valores)

    def _chk_modem(self):
        bb = self.props.get("gsm.version.baseband", "").strip(" ,")
        if not bb or bb.lower() in ("unknown", "null"):
            self.add_result("modem", WARN, "Versão do modem (baseband) vazia ou desconhecida",
                            "Pode indicar placa trocada, modem com defeito ou área do IMEI (EFS) apagada em conserto. "
                            "Coloque um chip e veja se o celular pega sinal e faz ligação.\n\n"
                            f"gsm.version.baseband = {bb or '(vazio)'}")
        else:
            self.add_result("modem", OK, "Modem presente e identificado", f"gsm.version.baseband = {bb}")

    def _chk_firmware(self):
        p = self.props
        parts, status = [], INFO
        csc = p.get("ro.csc.sales_code") or p.get("ro.boot.sales_code") or ""
        title = "Firmware / região"
        if csc:
            if csc.upper() in SAMSUNG_CSC_BR:
                parts.append(f"Samsung CSC {csc} — firmware brasileiro.")
                title = f"Firmware brasileiro (Samsung CSC {csc})"
            else:
                parts.append(f"Samsung CSC {csc} — firmware de FORA do Brasil.")
                status = WARN
        for key, label in (("ro.miui.region", "Região Xiaomi"), ("ro.product.mod_device", "Firmware Xiaomi"),
                           ("ro.carrier", "Operadora/região (ro.carrier)"), ("ro.product.locale", "Idioma de fábrica")):
            v = p.get(key, "")
            if v and v.lower() not in ("unknown", "null"):
                parts.append(f"{label}: {v}")
        if not parts:
            parts.append("O aparelho não expõe a região do firmware.")
        if status == WARN:
            title = f"Firmware de outro país (Samsung CSC {csc}) — possível importado"
        self.add_result("firmware", status, title,
                        "\n".join(parts) + "\n\nAparelho importado pode funcionar normalmente, mas sem homologação da "
                        "Anatel pode ser bloqueado na rede — confira a consulta da Anatel no painel ao lado.")

    def _chk_reset(self):
        out = self.sh("dumpsys package com.android.settings | grep -E 'firstInstallTime|lastUpdateTime'")
        first = parse_first_install(out)
        setup = self.sh("settings get secure user_setup_complete").strip()
        if setup == "0":
            self.add_result("reset", INFO, "Aparelho na configuração inicial (recém-resetado)",
                            "O assistente de configuração ainda não foi concluído. Ao configurar, veja se ele pede a "
                            "conta Google/Samsung de outra pessoa (bloqueio FRP).")
            return
        if not first or first.year < 2012:
            self.add_result("reset", INFO, "Data do último reset: não foi possível estimar",
                            "O aparelho não informou uma data confiável.")
            return
        dias = (datetime.datetime.now() - first).days
        quando = "hoje" if dias <= 0 else ("ontem" if dias == 1 else f"há {dias} dias")
        self.add_result("reset", INFO, f"Último reset / configuração: {first:%d/%m/%Y} ({quando})",
                        "Estimativa pela data de instalação dos apps do sistema, que é renovada a cada reset de "
                        "fábrica.\n\n• Se o vendedor diz que usa o celular há anos e o reset foi há poucos dias, "
                        "pergunte o motivo (aparelhos roubados costumam ser resetados logo).\n• Se o reset foi feito "
                        "agora, na sua frente, a data será de hoje — ótimo sinal.")

    def _chk_accounts(self):
        out = self.sh("dumpsys account")
        if "Permission Denial" in out or not out.strip() or "Can't find service" in out:
            self.add_result("accounts", INFO, "Não foi possível listar as contas do aparelho",
                            "Confira manualmente em Configurações → Contas.")
            return
        accs = parse_accounts(out)
        relevant = [(n, t) for n, t in accs if t in ACCOUNT_TYPES]
        if relevant:
            lines = [f"• {ACCOUNT_TYPES[t][0]}: {mask_emails(n)} — {ACCOUNT_TYPES[t][1]}" for n, t in relevant]
            self.add_result("accounts", WARN, f"{len(relevant)} conta(s) que travam o aparelho após reset",
                            "\n".join(lines) +
                            "\n\nNormal se o vendedor ainda usa o celular. Antes de pagar, ele deve remover as "
                            "contas e fazer o reset de fábrica na sua frente; senão o aparelho pode pedir a conta "
                            "dele depois do reset (FRP / Mi Cloud).")
        else:
            self.add_result("accounts", OK, "Nenhuma conta Google/Samsung/Xiaomi no aparelho",
                            f"Nenhuma conta que ative bloqueio pós-reset. Outras contas encontradas: {len(accs)}.")

    def _chk_battery(self):
        out = self.sh("dumpsys battery")
        health_map = {"1": "desconhecida", "2": "boa", "3": "superaquecida", "4": "esgotada (morta)",
                      "5": "sobretensão", "6": "falha", "7": "fria demais"}
        h = re.search(r"^\s*health:\s*(\d+)", out, re.M)
        lvl = re.search(r"^\s*level:\s*(\d+)", out, re.M)
        temp = re.search(r"^\s*temperature:\s*(\d+)", out, re.M)
        asoc = re.search(r"mSavedBatteryAsoc:\s*(\d+)", out)
        cyc_out = self.sh("cat /sys/class/power_supply/battery/cycle_count 2>/dev/null; echo ---; "
                          "cat /sys/class/power_supply/battery/battery_cycle 2>/dev/null")
        std, _sep, sams = cyc_out.partition("---")
        c1 = re.search(r"^\s*(\d+)\s*$", std, re.M)
        c2 = re.search(r"^\s*(\d+)\s*$", sams, re.M)
        parts, status = [], INFO
        title_bits = []
        if h:
            saude = health_map.get(h.group(1), h.group(1))
            parts.append(f"Estado informado pelo sistema: {saude}")
            title_bits.append(f"estado {saude}")
            if h.group(1) not in ("1", "2"):
                status = WARN
        if asoc:
            parts.append(f"Capacidade restante (Samsung): {asoc.group(1)}%")
            title_bits.append(f"{asoc.group(1)}% da capacidade")
            if int(asoc.group(1)) < 80:
                status = WARN
        if c1:
            parts.append(f"Ciclos de carga: {c1.group(1)}")
            title_bits.append(f"{c1.group(1)} ciclos")
        elif c2:
            parts.append(f"Contador de ciclos Samsung (battery_cycle): {c2.group(1)} (a unidade varia por modelo)")
        if lvl:
            parts.append(f"Carga atual: {lvl.group(1)}%")
        if temp:
            parts.append(f"Temperatura: {int(temp.group(1)) / 10:.1f} °C")
        if not parts:
            parts.append("O aparelho não informou dados de bateria.")
        title = "Bateria: " + (", ".join(title_bits) if title_bits else "dados limitados")
        if status == WARN:
            title += " — desgastada ou com problema"
        self.add_result("battery", status, title,
                        "\n".join(parts) + "\n\nBateria não indica roubo, mas ajuda a avaliar o estado e o preço. "
                        "Abaixo de 80% da capacidade a troca costuma ser recomendada.")

    def _chk_imei_adb(self):
        attempts = []
        for code in range(1, 7):
            attempts += [f"service call iphonesubinfo {code}",
                         f"service call iphonesubinfo {code} s16 com.android.shell",
                         f"service call iphonesubinfo {code} s16 com.android.shell s16 null"]
        for code in (3, 4, 5):
            for slot in (0, 1):
                attempts.append(f"service call iphonesubinfo {code} i32 {slot} s16 com.android.shell s16 null")
        found, null_hit = [], False
        self.log("    Tentando ler o IMEI pelo serviço de telefonia (várias tentativas, saídas omitidas)…")
        for cmd in attempts:
            out = self.sh(cmd, timeout=10, quiet=True)
            s = parse_parcel_string(out)
            if s:
                d = digits(s)
                if imei_plausivel(d) and d not in found:
                    self.log(f"    IMEI encontrado com: {cmd}")
                    found.append(d)
                elif len(d) >= 14 and set(d) == {"0"}:
                    self.log(f"    IMEI ZERADO retornado por: {cmd}")
                    null_hit = True
        self.ui(self._register_imeis, found, "ADB")
        if null_hit and not found:
            self.add_result("imei_nulo", BAD, "IMEI zerado/apagado",
                            "O sistema informou IMEI 000000000000000. Isso acontece quando a área do IMEI foi apagada "
                            "ou corrompida — comum em aparelhos com IMEI adulterado ou placa trocada. Não compre.")
        if found:
            self.add_result("imei_adb", INFO, "IMEI lido por ADB: " + ", ".join(found),
                            "Confira com o *#06#, a caixa, a nota fiscal e a bandeja do chip. "
                            "Use “Ler IMEI pela tela” para o programa comparar automaticamente com o *#06#.")
        else:
            self.add_result("imei_adb", INFO, "IMEI não pôde ser lido por ADB neste aparelho",
                            "Isso é comum em Android recente. Clique em “Ler IMEI pela tela” (desbloqueie o "
                            "celular antes) ou digite o IMEI do *#06# no painel à direita.")

    # ---- IMEI pela tela
    def read_imei_screen(self):
        if self.busy or self.dev_state != "device":
            return
        if not messagebox.askokcancel(
                "Ler IMEI pela tela",
                "Desbloqueie a tela do celular e deixe-o parado.\n\n"
                "O programa vai abrir o discador, digitar *#06# e ler o número da tela. "
                "Nenhuma ligação é feita."):
            return
        self._set_busy(True, "Lendo o IMEI pela tela do celular…")
        threading.Thread(target=self._imei_screen_worker, daemon=True).start()

    def _dump_ui(self):
        path = "/sdcard/checkcel_ui.xml"
        self.sh(f"uiautomator dump {path}", timeout=20)
        xml = self.sh(f"cat {path}", log_output=False)
        self.sh(f"rm -f {path}", quiet=True)
        texts = ui_texts(xml)
        found = imeis_from_text(texts)
        null = imei_null_in_texts(texts)
        self.log(f"    números lidos da tela: {found or 'nenhum'}" + ("  [IMEI NULO NA TELA]" if null else ""))
        return found, null

    def _imei_screen_worker(self):
        found, null = [], False
        try:
            self.sh("input keyevent KEYCODE_WAKEUP")
            self.sh("am start -a android.intent.action.DIAL")
            time.sleep(1.5)
            for key in ("KEYCODE_STAR", "KEYCODE_POUND", "KEYCODE_0", "KEYCODE_6", "KEYCODE_POUND"):
                self.sh(f"input keyevent {key}")
            time.sleep(2.0)
            found, null = self._dump_ui()
            if not found and not null:
                time.sleep(1.5)
                found, null = self._dump_ui()
            if not found and not null:
                self.log("    Segunda tentativa: abrindo o discador já com *#06#")
                self.sh("input keyevent KEYCODE_BACK")
                self.sh("am start -a android.intent.action.DIAL -d 'tel:*%2306%23'")
                time.sleep(2.0)
                found, null = self._dump_ui()
            self.sh("input keyevent KEYCODE_BACK")
            self.sh("input keyevent KEYCODE_BACK")
            self.sh("input keyevent KEYCODE_HOME")
        except Exception:
            self.log("ERRO ao ler IMEI pela tela:\n" + traceback.format_exc())
        self.ui(self._register_imeis, found, "tela *#06#")
        if null:
            self.add_result("imei_nulo", BAD, "A tela do *#06# mostra IMEI nulo/desconhecido",
                            "IMEI nulo (null, unknown ou zerado) indica área do IMEI apagada ou corrompida — comum "
                            "em aparelhos com IMEI adulterado ou placa trocada. Não compre.")
        if found:
            self.add_result("imei_tela", INFO, "IMEI lido da tela (*#06#): " + ", ".join(found),
                            "Agora confira esse número com a caixa, a nota fiscal e a bandeja do chip, e use-o nas "
                            "consultas online.")
        elif not null:
            self.add_result("imei_tela", WARN, "Não consegui ler o IMEI da tela",
                            "Verifique se a tela estava desbloqueada e se o *#06# mostrou o IMEI no celular. "
                            "Você pode digitar o número no painel à direita. Se quiser, me envie o log do terminal.")
        self.ui(self._finish_scan)

    def compare_imei_sources(self):
        adb_set = {im for im, s in self.imei_sources.items() if "ADB" in s}
        tela_set = {im for im, s in self.imei_sources.items() if "tela *#06#" in s}
        if adb_set and tela_set:
            if adb_set - tela_set:
                self._upsert_result("imei_cmp", BAD, "IMEI DIVERGENTE entre o sistema e a tela *#06#",
                                    f"ADB: {', '.join(sorted(adb_set))}\nTela: {', '.join(sorted(tela_set))}\n\n"
                                    "Números diferentes são um forte sinal de IMEI adulterado. Não compre.")
            else:
                self._upsert_result("imei_cmp", OK, "IMEI confere entre o sistema (ADB) e a tela *#06#",
                                    f"ADB: {', '.join(sorted(adb_set))}\nTela: {', '.join(sorted(tela_set))}")


# ---------------------------------------------------------------------------
# iPhone (pymobiledevice3)
# ---------------------------------------------------------------------------


class IosPanel(CheckPanel):
    PLATFORM = "iPhone"
    SITES = [SITE_CELULAR_SEGURO, SITE_ANATEL, SITE_APPLE]
    CHECKLIST = CHECKLIST_IOS
    AJUDA = AJUDA_IOS
    EXTRA_FIELDS = [("serial", "Nº de série:", True),
                    ("saude_ajustes", "Saúde (Ajustes) %:", False),
                    ("primeiro_uso", "1º uso (dd/mm/aaaa):", False)]

    def __init__(self, app, parent):
        self.udid = None
        self.lib_ok, self.lib_err = (ios.available() if ios else (False, "checkcel_ios.py não encontrado"))
        self.mux_error = None
        self.values = {}
        self.batt = None
        super().__init__(app, parent)

    def actions(self):
        return [("▶  Varrer", self.scan)]

    def imei_hint(self):
        return ("No iPhone: Ajustes › Geral › Sobre (ou disque *#06#). O nº de série vai no site da Apple. "
                "Saúde e 1º uso: Ajustes › Bateria › Saúde da Bateria (opcionais; melhoram a análise da bateria).")

    def can_act(self):
        return bool(self.udid)

    def connected(self):
        return bool(self.udid)

    def preferred_imei_source(self):
        return "iPhone (sistema)"

    def model_for_tac(self):
        if not self.values:
            return None
        name = ios.product_name(self.values.get("ProductType")) if ios else self.values.get("ProductType", "")
        return ["APPLE"], name, f"Apple {name}"

    def tac_verdict(self, spec_brand, spec, dev):
        name = dev[1]
        first = spec.split(",")[0]
        if norm(first) == norm("APPLE " + name) or norm(first) == norm(name):
            return OK, "o modelo indicado pelo IMEI é o mesmo do aparelho"
        if spec_brand.upper() == "APPLE":
            return WARN, "o IMEI indica outro modelo Apple (ou outro nome para o mesmo modelo) — confira"
        return BAD, "o IMEI pertence a OUTRA MARCA"

    def startup(self):
        if not self.lib_ok:
            self.status_var.set("Suporte a iPhone indisponível (biblioteca pymobiledevice3 não instalada)")
            self.summary_var.set("Para usar esta aba rodando pelo Python: pip install pymobiledevice3")
            self.log(f"iPhone: pymobiledevice3 indisponível: {self.lib_err}")
            return
        self.status_var.set("Nenhum iPhone conectado — clique em “Como conectar”")
        self._poll_tick()

    def shutdown(self):
        pass

    def _poll_tick(self):
        if not self.busy and not self.polling:
            self.polling = True
            threading.Thread(target=self._poll_worker, daemon=True).start()
        self.after(3000, self._poll_tick)

    def _poll_worker(self):
        try:
            devs = ios.list_devices()
            self.ui(self._apply_devices, devs, None)
        except Exception as e:
            self.ui(self._apply_devices, [], e)
        finally:
            self.polling = False

    def _apply_devices(self, devs, err):
        if self.busy:
            return
        if err is not None:
            msg = f"{type(err).__name__}: {err}"
            if msg != self.mux_error:
                self.log(f"iPhone: serviço usbmux indisponível — {msg}")
                self.mux_error = msg
            self.udid = None
            self.status_var.set("Serviço Apple não encontrado — instale o app Dispositivos Apple ou o iTunes")
            self._set_dot("#9e9e9e")
            self._update_buttons()
            return
        self.mux_error = None
        new = devs[0]["serial"] if devs else None
        if new != self.udid:
            self.log(f"iPhone: {new or 'nenhum'}")
            if new and self.udid and new != self.udid:
                self._reset_device_state()
                self.values = {}
                self.batt = None
            if new:
                self.app.focus_panel(self)
        self.udid = new
        if new:
            self.status_var.set(f"iPhone conectado ({new[:8]}…) — desbloqueie e clique em Varrer")
            self._set_dot(STATUS_COLOR[OK])
        else:
            self.status_var.set("Nenhum iPhone conectado — clique em “Como conectar”")
            self._set_dot("#9e9e9e")
        self._update_buttons()

    def scan(self):
        if self.busy or not self.udid:
            return
        self._set_busy(True, "Conectando… desbloqueie o iPhone e toque em “Confiar” se aparecer o aviso.")
        self._clear_results()
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        self.log("===== Início da varredura (iPhone) =====")
        try:
            data = ios.collect(self.udid, self.log, pair_timeout=60)
        except Exception as e:
            self.log("Falha ao conectar no iPhone:\n" + traceback.format_exc())
            self.add_result("conexao", WARN, "Não foi possível ler o iPhone", ios.friendly_error(e) +
                            "\n\nSe persistir, abra o terminal, copie o log e me envie.")
            self.ui(self._finish_scan)
            return
        for step in (self._ios_info, self._ios_activation, self._ios_findmy, self._ios_management,
                     self._ios_profiles, self._ios_battery, self._ios_imei):
            try:
                step(data)
            except Exception as e:
                self.log(f"ERRO em {step.__name__}:\n{traceback.format_exc()}")
                self.add_result("erro:" + step.__name__, WARN, f"Falha numa verificação ({step.__name__})",
                                f"{e}\n\nAbra o terminal, copie o log e me envie.")
        self.log("===== Fim da varredura =====")
        self.ui(self._finish_scan)

    def _ios_info(self, data):
        v = data.get("values") or {}
        self.values = v
        name = ios.product_name(v.get("ProductType"))
        region = v.get("RegionInfo", "")
        regiao = APPLE_REGIOES.get(region, "")
        self.device_info = {
            "Modelo": name, "Identificador": v.get("ProductType", "?"),
            "Nº do modelo": f"{v.get('ModelNumber', '?')} {region}".strip(),
            "Região de venda": f"{region} ({regiao})" if regiao else (region or "?"),
            "iOS": f"{v.get('ProductVersion', '?')} ({v.get('BuildVersion', '?')})",
            "Nº de série": v.get("SerialNumber", "?"),
            "Modem": v.get("BasebandVersion", "") or "(não informado)",
        }
        self.ui(self.extra_vars["serial"].set, v.get("SerialNumber", ""))
        self.log("    Aparelho: " + "; ".join(f"{k}={val}" for k, val in self.device_info.items()))
        self.add_result("info", INFO, f"Aparelho: Apple {name}, iOS {v.get('ProductVersion', '?')}",
                        "\n".join(f"{k}: {val}" for k, val in self.device_info.items()) +
                        "\n\nConfira se o modelo e o nº de série batem com a caixa, a nota fiscal e o site da Apple.")
        dev_name = v.get("DeviceName")
        if dev_name:
            self.add_result("nome", INFO, f"Nome do aparelho: “{dev_name}”",
                            "É o nome que o dono deu ao iPhone (Ajustes › Geral › Sobre › Nome). Se tiver o nome "
                            "de outra pessoa e não do vendedor, pergunte de quem é o aparelho.")
        if not v.get("BasebandVersion") and str(v.get("DeviceClass", "iPhone")) == "iPhone":
            self.add_result("modem", WARN, "Versão do modem não informada",
                            "Num iPhone normal o modem sempre aparece. Pode indicar placa com defeito ou modem "
                            "apagado. Teste com um chip se ele pega sinal.")

    def _ios_activation(self, data):
        st = (data.get("values") or {}).get("ActivationState", "")
        if st == "Activated":
            self.add_result("ativacao", OK, "iPhone ativado normalmente", f"ActivationState = {st}")
        elif st:
            self.add_result("ativacao", WARN, f"iPhone não ativado (estado: {st})",
                            "O aparelho ainda não passou pela ativação (recém-apagado ou travado). Ao configurar, se "
                            "ele pedir o Apple ID e a senha de outra pessoa, é Bloqueio de Ativação: não compre.")
        else:
            self.add_result("ativacao", INFO, "Estado de ativação não informado", "")

    def _ios_findmy(self, data):
        fm = data.get("fmip")
        assoc = fm.get("IsAssociated") if isinstance(fm, dict) else None
        if assoc is True:
            self.add_result("findmy", WARN, "Buscar iPhone está ATIVADO",
                            "Enquanto o Buscar estiver ativo, o aparelho fica preso ao Apple ID do dono "
                            "(Bloqueio de Ativação). Antes de pagar, o vendedor deve desativar o Buscar, sair do "
                            "Apple ID e apagar o aparelho na sua frente.")
        elif assoc is False:
            self.add_result("findmy", OK, "Buscar iPhone desativado", f"com.apple.fmip = {fm}")
        elif isinstance(fm, dict) and not fm:
            self.add_result("findmy", INFO, "Buscar iPhone: o iPhone não informa pelo cabo",
                            "Os iPhones atuais não revelam pelo cabo se o Buscar está ativo. Confira manualmente em "
                            "Ajustes › [nome] › Buscar › Buscar iPhone (deve estar desativado) e veja se não há "
                            "Apple ID conectado no topo dos Ajustes.")
        else:
            self.add_result("findmy", INFO, "Buscar iPhone: não deu para ler pelo cabo",
                            "Confira manualmente em Ajustes › [nome] › Buscar › Buscar iPhone (deve estar "
                            "desativado) e veja se não há Apple ID conectado no topo dos Ajustes.\n\n"
                            f"Detalhe técnico: {data.get('fmip_error') or fm}")

    def _ios_management(self, data):
        cc = data.get("cloud")
        if data.get("cloud_error") and cc is None:
            self.add_result("gerenciamento", INFO, "Não foi possível ler a configuração de gerenciamento",
                            "Confira em Ajustes › Geral › VPN e Gerenciamento de Dispositivos.\n\n"
                            f"Detalhe técnico: {data['cloud_error']}")
            return
        cc = cc or {}
        org = cc.get("OrganizationName") or cc.get("OrganizationDepartment") or ""
        url = cc.get("ConfigurationURL") or ""
        supervised = bool(cc.get("IsSupervised"))
        dep = bool(url) or bool(cc.get("IsMandatory")) or bool(cc.get("IsMDMUnremovable"))
        resumo = "\n".join(f"{k} = {val}" for k, val in cc.items()) or "(vazio)"
        if dep:
            self.add_result("gerenciamento", BAD,
                            f"Registrado no gerenciamento de uma organização{(': ' + org) if org else ''}",
                            "Este iPhone está inscrito no Apple Business/School Manager (registro automático). "
                            "Mesmo depois de apagado, ele volta a ser gerenciado pela organização, que pode "
                            "restringir ou travar o aparelho. Isso é típico de aparelho de empresa (ou financiado "
                            "por gerenciamento). Só compre com a liberação formal da organização.\n\n" + resumo)
        elif supervised:
            self.add_result("gerenciamento", WARN, f"iPhone supervisionado{(' por ' + org) if org else ''}",
                            "Supervisão dá controle avançado a quem configurou (empresa, escola ou o próprio dono via "
                            "Apple Configurator). Peça para remover antes da compra; um “Apagar conteúdo e ajustes” "
                            "costuma desfazer a supervisão local.\n\n" + resumo)
        else:
            self.add_result("gerenciamento", OK, "Não supervisionado e sem registro em organização",
                            "Nenhuma organização controla este iPhone.\n\n" + resumo)

    def _ios_profiles(self, data):
        pl = data.get("profiles")
        if pl is None:
            if data.get("profiles_error"):
                self.add_result("perfis", INFO, "Não foi possível listar os perfis instalados",
                                "Confira em Ajustes › Geral › VPN e Gerenciamento de Dispositivos.")
            return
        meta = pl.get("ProfileMetadata") or {}
        if not meta:
            self.add_result("perfis", OK, "Nenhum perfil de configuração instalado", "")
            return
        lines, worst = [], WARN
        for ident, m in meta.items():
            m = m or {}
            nome = m.get("PayloadDisplayName") or ident
            org = m.get("PayloadOrganization") or ""
            remov = m.get("PayloadRemovalDisallowed")
            is_mdm = "mdm" in (ident + " " + nome).lower()
            if is_mdm or remov:
                worst = BAD
            lines.append(f"• {nome}" + (f" — {org}" if org else "") + (" [MDM]" if is_mdm else "") +
                         (" [remoção bloqueada]" if remov else "") + f"\n  ({ident})")
        title = ("Perfil de gerenciamento (MDM) instalado" if worst == BAD
                 else f"{len(meta)} perfil(is) de configuração instalado(s)")
        self.add_result("perfis", worst, title,
                        "\n".join(lines) + "\n\nPerfis podem impor VPN, restrições e gerenciamento remoto. Peça "
                        "ao vendedor para removê-los (Ajustes › Geral › VPN e Gerenciamento de Dispositivos). "
                        "Perfil MDM ou com remoção bloqueada indica aparelho de empresa.")

    BATT_IDS = ("bateria", "bateria_ciclos", "bateria_diferenca", "bateria_acima", "bateria_coerencia",
                "bateria_horas", "bateria_ritmo", "bateria_horas_uso", "bateria_chip", "bateria_falha")

    def _ios_battery(self, data):
        b = data.get("battery")
        if not b:
            self.batt = None
            self.add_result("bateria", INFO, "Bateria: dados indisponíveis",
                            "Confira em Ajustes › Bateria › Saúde da Bateria." +
                            (f"\n\nDetalhe técnico: {data.get('battery_error')}" if data.get("battery_error") else ""))
            return
        m = ios_battery_metrics(b, data.get("battery_extra"))
        self.log(f"    Métricas da bateria: {m}")
        self.batt = m
        if m.get("first_use_chip"):
            self.ui(self._fill_first_use, f"{m['first_use_chip']:%d/%m/%Y}")
        self.ui(self._battery_eval)

    def _fill_first_use(self, text):
        if not self.extra_vars["primeiro_uso"].get().strip():
            self.extra_vars["primeiro_uso"].set(text)

    def _extra_edited(self, key):
        if key in ("saude_ajustes", "primeiro_uso") and self.batt and not self.busy:
            self._battery_eval()

    def _battery_eval(self):
        if not self.batt:
            return
        txt = self.extra_vars["saude_ajustes"].get().strip().rstrip("%").strip()
        settings_pct = int(txt) if txt.isdigit() and 1 <= int(txt) <= 110 else None
        first_use = parse_date_br(self.extra_vars["primeiro_uso"].get())
        name = ios.product_name(self.values.get("ProductType")) if (ios and self.values) else ""
        found = ios_battery_findings(self.batt, name, settings_pct, first_use)
        ids = {f[0] for f in found}
        for rid in self.BATT_IDS:
            if rid not in ids:
                self._remove_result(rid)
        for rid, st, title, detail in found:
            self._upsert_result(rid, st, title, detail)
        if not self.busy:
            self._resort()

    def _ios_imei(self, data):
        v = data.get("values") or {}
        imeis = []
        for k in ("InternationalMobileEquipmentIdentity", "InternationalMobileEquipmentIdentity2"):
            d = digits(str(v.get(k, "")))
            if d:
                imeis.append(d)
        valid = [d for d in imeis if imei_valido(d)]
        self.ui(self._register_imeis, valid, "iPhone (sistema)")
        if valid:
            self.add_result("imei", INFO, "IMEI informado pelo iPhone: " + ", ".join(valid),
                            "Confira com Ajustes › Geral › Sobre, com a caixa, a nota fiscal e a bandeja do chip, e use "
                            "nas consultas online.")
        elif imeis:
            self.add_result("imei", BAD, "IMEI inválido informado pelo iPhone: " + ", ".join(imeis),
                            "O número não passa na validação. Pode indicar IMEI adulterado ou placa com problema.")
        elif str(v.get("DeviceClass", "iPhone")) == "iPhone":
            self.add_result("imei", WARN, "O iPhone não informou o IMEI",
                            "Veja em Ajustes › Geral › Sobre. IMEI ausente num iPhone é sinal de problema na placa.")


def selftest():
    """Diagnóstico sem interface: python checkcel.py --selftest (grava checkcel_selftest.txt)."""
    lines = [f"{APP_NAME} {VERSION} — Python {sys.version.split()[0]} — {sys.platform}",
             f"frozen: {getattr(sys, 'frozen', False)}", f"adb: {find_adb()}"]
    tac = resource_path("tacdb.tsv.gz")
    lines.append(f"tacdb: {tac}")
    if tac:
        lines.append(f"  35941061 -> {tac_lookup_file(tac, ['35941061']).get('35941061')}")
    if ios:
        ok, err = ios.available()
        lines.append(f"pymobiledevice3: {ok} {err}")
        if ok:
            try:
                from pymobiledevice3.services.mobile_config import MobileConfigService  # noqa: F401
                from pymobiledevice3.services.diagnostics import DiagnosticsService  # noqa: F401
                from pymobiledevice3.lockdown import create_using_usbmux  # noqa: F401
                lines.append(f"  serviços importados; iPhone15,2 -> {ios.product_name('iPhone15,2')}")
            except Exception as e:
                lines.append(f"  ERRO ao importar serviços: {e!r}")
            try:
                lines.append(f"  list_devices: {ios.list_devices()}")
            except Exception as e:
                lines.append(f"  list_devices: {type(e).__name__}: {e}")
    else:
        lines.append("checkcel_ios: não importado")
    text = "\n".join(lines)
    print(text)
    try:
        with open(os.path.join(app_dir(), "checkcel_selftest.txt"), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass


def main():
    if "--finish-update" in sys.argv:
        finish_update(sys.argv)
        return
    if "--selftest" in sys.argv:
        selftest()
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    root.title(f"{APP_NAME} {VERSION} — verificação de procedência de celular")
    root.geometry("1180x760")
    root.minsize(980, 640)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
