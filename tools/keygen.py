"""
服务端 / 卖家专用发卡签发工具（切勿打包分发给买家！）
用法示例：
  1. 签发 1 年多店专业版（绑定买家机器码）：
     python tools/keygen.py issue --machine AE-1A2B-3C4D-5E6F-7890 --plan PRO --days 365 --customer "张三电商"
  2. 签发 1 个月单店标准版：
     python tools/keygen.py issue --machine AE-1A2B-3C4D-5E6F-7890 --plan STANDARD --days 30 --customer "李四"
  3. 签发企业局域网版（不限店铺数，允许局域网协同）：
     python tools/keygen.py issue --machine AE-1A2B-3C4D-5E6F-7890 --plan ENTERPRISE --days 365 --customer "深圳XX科技"
"""

import argparse
import base64
import json
import secrets
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

ROOT_DIR = Path(__file__).resolve().parent.parent
KEYS_DIR = ROOT_DIR / "keys"
PRIVATE_KEY_PATH = KEYS_DIR / "ed25519_private.pem"
PUBLIC_KEY_PATH = KEYS_DIR / "ed25519_public.pem"

PLANS = {
    "TRIAL": {"max_shops": 1, "max_users": 2, "allow_lan": False},
    "STANDARD": {"max_shops": 2, "max_users": 2, "allow_lan": False},
    "PRO": {"max_shops": 10, "max_users": 5, "allow_lan": False},
    "ENTERPRISE": {"max_shops": 999, "max_users": 15, "allow_lan": True},
}


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def init_keys():
    KEYS_DIR.mkdir(parents=True, exist_ok=True)
    if PRIVATE_KEY_PATH.exists():
        print(f"[!] 私钥已存在: {PRIVATE_KEY_PATH}，为防已有客户授权失效，跳过重新生成。")
        print(f"    如需查看公钥，请查看: {PUBLIC_KEY_PATH}")
        return

    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key()
    PRIVATE_KEY_PATH.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_pem = pub.private_bytes if False else pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    PUBLIC_KEY_PATH.write_bytes(pub_pem)
    print(f"[OK] 已生成 Ed25519 密钥对:\n  私钥(绝密): {PRIVATE_KEY_PATH}\n  公钥(内置客户端): {PUBLIC_KEY_PATH}")
    print("\n请将以下公钥粘贴至 backend/license_mgr.py 的 EMBEDDED_PUBLIC_KEY_PEM:\n")
    print(pub_pem.decode("utf-8"))


def issue_license(machine_id: str, plan: str, days: int, shops: int, users: int, customer: str, allow_lan: bool, out_file: str):
    if not PRIVATE_KEY_PATH.exists():
        print(f"[Error] 未找到签名私钥 {PRIVATE_KEY_PATH}，请先运行 `python tools/keygen.py init-keys`。")
        sys.exit(1)

    plan = plan.upper()
    if plan not in PLANS:
        print(f"[Error] 不支持的套餐类型: {plan}，可选: {list(PLANS.keys())}")
        sys.exit(1)

    priv_key = serialization.load_pem_private_key(PRIVATE_KEY_PATH.read_bytes(), password=None)
    now_ts = int(time.time())
    expire_at = 0 if days <= 0 else now_ts + days * 86400

    max_shops = shops if shops > 0 else PLANS[plan]["max_shops"]
    max_users = users if users > 0 else PLANS[plan]["max_users"]
    lan_flag = allow_lan or PLANS[plan]["allow_lan"]

    payload = {
        "v": 1,
        "machine_id": machine_id.strip(),
        "plan": plan,
        "max_shops": max_shops,
        "max_users": max_users,
        "allow_lan": lan_flag,
        "issued_at": now_ts,
        "expire_at": expire_at,
        "customer": customer.strip(),
        "nonce": secrets.token_hex(4),
    }

    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig_bytes = priv_key.sign(payload_bytes)
    token = f"AE1.{b64u_encode(payload_bytes)}.{b64u_encode(sig_bytes)}"

    print("\n================ 正版授权激活码 ================")
    print(f"客户名称: {customer or '未填写'}")
    print(f"绑定机器: {machine_id}")
    print(f"套餐版本: {plan} (最多 {max_shops} 个店铺, {max_users} 个员工账号, 局域网协同={'开启' if lan_flag else '关闭'})")
    print(f"有效天数: {'永久' if days <= 0 else f'{days} 天'}")
    print("\n请复制下方完整激活码发送给客户：\n")
    print(token)
    print("\n================================================")

    if out_file:
        Path(out_file).write_text(token, encoding="utf-8")
        print(f"[OK] 已同步写入授权文件: {out_file}")


def main():
    parser = argparse.ArgumentParser(description="AliExpress 全托管桌面版商业授权签发工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-keys", help="生成新的 Ed25519 私钥/公钥对")

    p_issue = sub.add_parser("issue", help="为客户机器码签发正版激活码")
    p_issue.add_argument("--machine", required=True, help="客户客户端显示的硬件机器码（如 AE-XXXX-...，传 * 表示不限机器）")
    p_issue.add_argument("--plan", default="PRO", choices=["TRIAL", "STANDARD", "PRO", "ENTERPRISE"], help="套餐版本")
    p_issue.add_argument("--days", type=int, default=365, help="有效天数（0 表示永久买断）")
    p_issue.add_argument("--shops", type=int, default=0, help="自定义店铺数量上限（0 表示使用套餐默认值）")
    p_issue.add_argument("--users", type=int, default=0, help="自定义员工账号上限（0 表示使用套餐默认值）")
    p_issue.add_argument("--customer", default="", help="客户备注名称")
    p_issue.add_argument("--allow-lan", action="store_true", help="强制开启局域网多端协同")
    p_issue.add_argument("--out", default="", help="可选：同时导出为 .lic 授权文件路径")

    args = parser.parse_args()
    if args.cmd == "init-keys":
        init_keys()
    elif args.cmd == "issue":
        issue_license(args.machine, args.plan, args.days, args.shops, args.users, args.customer, args.allow_lan, args.out)


if __name__ == "__main__":
    main()
