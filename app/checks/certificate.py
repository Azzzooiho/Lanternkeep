"""HTTPS certificate: how many days are left, and do browsers trust it?"""
from __future__ import annotations

import asyncio
import ssl

from cryptography import x509

from app.checks import net
from app.checks.base import CheckType, Context, HostSetting, Result, Setting


class Certificate(CheckType):
    name = "certificate"
    settings = (HostSetting("host", required=True), Setting("port", "number", 443, low=1, high=65535), Setting("days", "number", 14, low=1, high=365),
                Setting("any_certificate", "yes", False, advanced=True))
    every = "6h"

    def target(self, config: dict) -> tuple[str, int]:
        return config["host"], config["port"]

    async def run(self, config: dict, context: Context) -> Result:
        trusted, why = True, ""
        try:
            try:
                raw = await net.certificate(*self.target(config), 8, verify=True)
            except ssl.SSLCertVerificationError as exc:
                trusted, why = False, exc.verify_message
                raw = await net.certificate(*self.target(config), 8)
        except (net.NoAddress, net.Forbidden) as exc:
            return net.failed(exc, config["host"], 8)
        except (TimeoutError, asyncio.TimeoutError):
            return Result("down", "port.timeout", {"n": config["port"]})
        except ssl.SSLError as exc:
            return Result("unknown", "certificate.no_https", {}, str(exc)[:200])
        except OSError as exc:
            return Result("down", "port.closed", {"n": config["port"]}, str(exc)[:200])
        end = int(x509.load_der_x509_certificate(raw).not_valid_after_utc.timestamp())
        days, numbers = (end - context.now) // 86400, {"days": ((end - context.now) / 86400, "days")}
        if end <= context.now:
            return Result("down", "certificate.expired", {"at": end}, why, numbers)
        if not trusted and not config["any_certificate"]:
            return Result("degraded", "certificate.not_trusted", {"n": days}, why, numbers)
        return Result("degraded" if days < config["days"] else "ok", "certificate.soon" if days < config["days"] else "certificate.ok", {"n": days}, why, numbers)


CHECK = Certificate()
