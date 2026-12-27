"""本机开发演示入口。仅在显式指定内网 IP 时允许局域网访问。"""

import argparse
import ipaddress
import os
import subprocess
import sys
from pathlib import Path

from config import DEFAULT_PORT


def manage(*args):
    subprocess.run([sys.executable, "manage.py", *args], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lan", type=ipaddress.IPv4Address, help="本机局域网 IPv4 地址")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    os.chdir(Path(__file__).parent)
    if args.lan:
        if not any(
            args.lan in ipaddress.ip_network(cidr)
            for cidr in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
        ):
            parser.error("仅限本机内网地址")
        os.environ.update(
            DJANGO_ALLOWED_HOSTS=f"127.0.0.1,localhost,{args.lan}",
            DJANGO_DEBUG="0",
            QWEN_FREE_CONFIRMED="0",
        )
    manage("migrate", "--noinput")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    from django.conf import settings

    django.setup()
    from datahub.models import AirQualityRecord

    if not AirQualityRecord.objects.exclude(source="legacy").exists():
        print("首次运行需要联网。正在准备监测归档、示例城市气象及预测实验。", flush=True)
        cities = "北京,南京,上海,广州,深圳,成都,长沙,怀化"
        try:
            manage("collect_public", "--days", "2")
        except subprocess.CalledProcessError:
            print("归档暂不可用，继续尝试接口采集。")
        manage("sync_data", "--days", "31", "--workers", "3", "--cities", cities)
        if not AirQualityRecord.objects.exclude(source="legacy").exists():
            raise SystemExit("暂时没有有效数据，检查网络后重新启动。")
        manage("train_forecast", "--workers", "2", "--cities", cities)
    print(f"浏览器访问 http://{args.lan or '127.0.0.1'}:{args.port}/", flush=True)
    flags = ["--insecure"] if not settings.DEBUG else []
    manage("runserver", f"{args.lan or '127.0.0.1'}:{args.port}", "--noreload", *flags)


if __name__ == "__main__":
    main()
