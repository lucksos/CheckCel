# -*- coding: utf-8 -*-
"""
Coleta de dados de iPhone/iPad para o CheckCel, usando a biblioteca pymobiledevice3.

É opcional: se a biblioteca não estiver instalada, só a aba Android funciona.
Requisito no Windows: app "Dispositivos Apple" (Microsoft Store) ou iTunes instalado,
pois eles trazem o serviço Apple Mobile Device, que o pymobiledevice3 usa para falar com o aparelho.
"""

import asyncio
import datetime
import json


def available():
    try:
        import pymobiledevice3  # noqa: F401
        return True, ""
    except Exception as e:  # pragma: no cover
        return False, str(e)


def product_name(product_type):
    try:
        from pymobiledevice3.irecv_devices import IRECV_DEVICES
        for d in IRECV_DEVICES:
            if d.product_type == product_type:
                return d.display_name
    except Exception:
        pass
    return product_type or "?"


def plain(obj, depth=0):
    """Converte valores de plist (bytes, datas…) em tipos simples, para log e análise."""
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        return {str(k): plain(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [plain(v, depth + 1) for v in obj]
    if isinstance(obj, (bytes, bytearray)):
        return f"<{len(obj)} bytes>"
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


async def _list_devices():
    from pymobiledevice3 import usbmux
    devs = await usbmux.list_devices()
    return [{"serial": d.serial, "connection": d.connection_type} for d in devs]


def list_devices():
    """Lista aparelhos Apple vistos pelo serviço usbmux (só USB)."""
    return [d for d in asyncio.run(_list_devices()) if d["connection"] == "USB"]


async def _collect(udid, log, pair_timeout):
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.mobile_config import MobileConfigService
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    data = {"values": {}, "fmip": None, "fmip_error": None, "cloud": None, "cloud_error": None,
            "profiles": None, "profiles_error": None, "battery": None, "battery_extra": {}, "battery_error": None}
    log("    Conectando ao lockdownd (se aparecer “Confiar neste computador?” no iPhone, toque em Confiar)…")
    lockdown = await create_using_usbmux(serial=udid, autopair=True, pair_timeout=pair_timeout, label="CheckCel")
    try:
        # Os valores lidos antes do pareamento são limitados; relê depois de parear.
        data["values"] = plain(await lockdown.get_value())
        log(f"    lockdown: {len(data['values'])} valores lidos")
        try:
            data["fmip"] = plain(await lockdown.get_value(domain="com.apple.fmip"))
            log(f"    com.apple.fmip: {data['fmip']}")
        except Exception as e:
            data["fmip_error"] = f"{type(e).__name__}: {e}"
            log(f"    com.apple.fmip indisponível: {data['fmip_error']}")
        try:
            async with MobileConfigService(lockdown) as mc:
                try:
                    data["cloud"] = plain(await mc.get_cloud_configuration())
                    log(f"    CloudConfiguration: {data['cloud']}")
                except Exception as e:
                    data["cloud_error"] = f"{type(e).__name__}: {e}"
                    log(f"    CloudConfiguration: erro {data['cloud_error']}")
                try:
                    data["profiles"] = plain(await mc.get_profile_list())
                    log(f"    Perfis: {data['profiles']}")
                except Exception as e:
                    data["profiles_error"] = f"{type(e).__name__}: {e}"
                    log(f"    Perfis: erro {data['profiles_error']}")
        except Exception as e:
            data["cloud_error"] = data["profiles_error"] = f"{type(e).__name__}: {e}"
            log(f"    Serviço MCInstall indisponível: {data['cloud_error']}")
        try:
            async with DiagnosticsService(lockdown) as d:
                data["battery"] = plain(await d.get_battery())
                data["battery_extra"] = {}
                for cls in ("AppleSmartBattery", "AppleSmartBatteryPack"):
                    try:
                        r = await d.ioregistry(ioclass=cls)
                        if r:
                            data["battery_extra"][cls] = plain(r)
                    except Exception as e:
                        log(f"    IORegistry {cls}: {type(e).__name__}: {e}")
                log("    ===== DADOS BRUTOS DA BATERIA (para análise) =====\n" +
                    json.dumps({"IOPMPowerSource": data["battery"], **data["battery_extra"]},
                               indent=1, ensure_ascii=False, default=str, sort_keys=True) +
                    "\n    ===== FIM DOS DADOS DA BATERIA =====")
        except Exception as e:
            data["battery_error"] = f"{type(e).__name__}: {e}"
            log(f"    Diagnóstico de bateria indisponível: {data['battery_error']}")
    finally:
        try:
            await lockdown.close()
        except Exception:
            pass
    return data


def collect(udid, log, pair_timeout=60):
    """Lê tudo o que interessa do aparelho. Levanta exceção se não conseguir conectar/parear."""
    return asyncio.run(_collect(udid, log, pair_timeout))


FRIENDLY_ERRORS = {
    "PasswordRequiredError": "Desbloqueie o iPhone (digite o código) e clique em Varrer de novo.",
    "UserDeniedPairingError": "No iPhone foi tocado “Não Confiar”. Desconecte, conecte de novo e toque em Confiar.",
    "PairingDialogResponsePendingError": "Toque em “Confiar” no aviso do iPhone e digite o código, depois clique em Varrer.",
    "NotTrustedError": "O iPhone não confia neste computador. Toque em Confiar no aviso.",
    "FatalPairingError": "O pareamento falhou. Desconecte, conecte de novo e tente outra vez.",
    "ConnectionFailedToUsbmuxdError": "Serviço Apple não encontrado. Instale o app Dispositivos Apple (Microsoft Store) ou o iTunes.",
    "NoDeviceConnectedError": "Nenhum iPhone conectado.",
    "TimeoutError": "Tempo esgotado esperando o iPhone. Desbloqueie, toque em Confiar e tente de novo.",
}


def friendly_error(exc):
    name = type(exc).__name__
    return FRIENDLY_ERRORS.get(name, f"{name}: {exc}")
