import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

TZ = ZoneInfo("Asia/Shanghai")

# 测试中心的模拟时间；仅进程内有效，重启后自动恢复真实时间
_simulated_now: datetime | None = None


def real_now() -> datetime:
    """真实当前本地时间（不受测试模式影响）。"""
    return datetime.now(TZ).replace(tzinfo=None)


def now() -> datetime:
    """当前生效时间（测试模式下为模拟时间）。"""
    if _simulated_now is not None:
        return _simulated_now
    return real_now()


def simulated_now() -> datetime | None:
    return _simulated_now


def set_simulated_now(value: datetime | None) -> None:
    global _simulated_now
    _simulated_now = value


class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(DATA_DIR / 'duty.db').as_posix()}"
    )
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "admin123")
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    base_url: str = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    # 通知里 H5 确认链接使用的域名，可单独配置短域名；留空则复用 BASE_URL
    link_base_url: str = (os.getenv("LINK_BASE_URL") or base_url).rstrip("/")
    # H5 链接 token 的随机字节数，9 字节生成 12 个字符（约 72 位熵）
    h5_token_bytes: int = int(os.getenv("H5_TOKEN_BYTES", "9"))

    # 展示页（/board）访问令牌；留空表示未启用展示页
    board_token: str = os.getenv("BOARD_TOKEN", "")

    # 软件名称 / 副标题的初始值，首次启动写入数据库后可在“系统设置”里修改
    app_name: str = os.getenv("APP_NAME", "值班排班")
    app_subtitle: str = os.getenv("APP_SUBTITLE", "部门轮值 · 排班与通知")
    app_developer: str = os.getenv("APP_DEVELOPER", "小迪")

    wecom_webhook: str = os.getenv("WECOM_WEBHOOK", "")

    sms_provider: str = os.getenv("SMS_PROVIDER", "mock")
    sms_primary: str = os.getenv("SMS_PRIMARY", "mock")
    sms_backup: str = os.getenv("SMS_BACKUP", "")
    sms_total_limit: int = int(os.getenv("SMS_TOTAL_LIMIT", "200"))

    aliyun_access_key_id: str = os.getenv("ALIYUN_ACCESS_KEY_ID", "")
    aliyun_access_key_secret: str = os.getenv("ALIYUN_ACCESS_KEY_SECRET", "")
    aliyun_sign_name: str = os.getenv("ALIYUN_SIGN_NAME", "")
    aliyun_template_code: str = os.getenv("ALIYUN_TEMPLATE_CODE", "")

    tencent_secret_id: str = os.getenv("TENCENT_SECRET_ID", "")
    tencent_secret_key: str = os.getenv("TENCENT_SECRET_KEY", "")
    tencent_sms_app_id: str = os.getenv("TENCENT_SMS_APP_ID", "")
    tencent_sign_name: str = os.getenv("TENCENT_SIGN_NAME", "")
    tencent_template_id: str = os.getenv("TENCENT_TEMPLATE_ID", "")
    tencent_region: str = os.getenv("TENCENT_REGION", "ap-guangzhou")

    handoff_confirm_minutes: int = int(os.getenv("HANDOFF_CONFIRM_MINUTES", "60"))
    worker_interval_seconds: int = int(os.getenv("WORKER_INTERVAL_SECONDS", "20"))
    plan_horizon_days: int = int(os.getenv("PLAN_HORIZON_DAYS", "60"))


settings = Settings()
