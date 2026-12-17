import secrets
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"

for _d in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR):
    _d.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "专升本 AI 备考系统"
    version: str = "0.1.0"
    host: str = "0.0.0.0"
    port: int = 8000
    # 仅供测试夹具使用：跳过账号门禁并以管理员上下文运行，让历史单用户用例免登录。
    # 生产环境绝不设置；默认 False。
    auth_disabled: bool = False

    database_url: str = f"sqlite:///{(DATA_DIR / 'app.db').as_posix()}"
    # 访问口令不在这里配：它存在数据库里、可在网页「设置 → 访问口令」随时改，
    # 放 .env 会导致"改了不生效"的困惑。
    secret_key: str = "change-me-to-a-random-string"

    ai_provider: str = "openai_compatible"
    ai_base_url: str = "https://api.deepseek.com/v1"
    ai_model: str = "deepseek-chat"
    ai_api_key: str = ""
    ai_temperature: float = 0.3
    ai_timeout: int = 90

    # ---- 多模型配置（API Key 只放后端环境变量，绝不入库/下发前端） ----
    # AI_MODELS：JSON 数组。每项：
    # {"id","label","provider":"openai_compatible|anthropic","base_url","model",
    #  "api_key_env":"AI_API_KEY","vision":false,"price_in":0,"price_out":0,
    #  "max_output_tokens":1800}
    # price_in / price_out 单位为「元 / 千 tokens」，仅用于估算费用。
    ai_models: str = ""
    # 默认模型 id（AI_MODELS 里的 id）；留空则使用上面的 AI_MODEL 旧配置
    ai_default_model: str = ""
    # 备用模型 id，逗号分隔，主模型失败时按顺序尝试
    ai_fallback_models: str = ""
    # 图片识题默认模型 id，留空自动选第一个 vision=true 的已配置模型
    ai_vision_model: str = ""
    # 每日调用额度（0 = 不限制）；网页「设置 → AI」里可覆盖
    ai_daily_token_limit: int = 0
    ai_daily_cost_limit: float = 0
    ai_max_output_tokens: int = 1800
    # 追问时带入的历史上下文预算（字符数）
    ai_context_chars: int = 12000
    # 单次图片识题上传上限（MB）
    ai_ocr_max_mb: int = 8

    max_upload_mb: int = 10

    # ---- 历年真题资料库（阶段一：上传/存储/审计相关配置，均非密钥） ----
    # 本地文件存储根目录（测试可覆盖为临时目录）
    upload_root: Path = UPLOAD_DIR
    # 资料库应用审计日志（下载/预览/发布/归档等 JSON Lines，可用于按卷审计导出）
    exam_audit_log: Path = DATA_DIR / "logs" / "exam_bank_audit.jsonl"
    exam_upload_max_mb: int = 50
    exam_paper_max_files: int = 30
    exam_paper_max_mb: int = 200
    exam_storage_quota_mb: int = 5120
    exam_parse_model: str = ""
    # 阶段二：解析分块大小（字符数）与单次输出上限
    exam_parse_chunk_chars: int = 6000
    # 答案卷分块更小：答案抽取输出（含推导/原文片段）容易撞单次输出上限被截断成非法 JSON
    exam_answer_chunk_chars: int = 2800
    exam_parse_max_tokens: int = 4000
    exam_dup_hamming: int = 3
    exam_dup_jaccard: float = 0.82
    exam_sample_ratio: float = 0.1
    exam_sample_min: int = 5
    exam_batch_max_papers: int = 10
    # 存储抽象层：local（默认）/ s3（预留，需另装 boto3）；对象存储密钥只放 .env
    storage_backend: str = "local"
    s3_endpoint: str = ""
    s3_region: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_prefix: str = "zb2027/"
    s3_presign_ttl: int = 300


settings = Settings()


# 会话 token 的签名密钥必须是随机的：默认值写在示例文件里等于公开，
# 谁都能拿它伪造一张"已登录"的票。首次启动自动换成随机串并写回 .env。
_PLACEHOLDER_SECRET = "change-me-to-a-random-string"


def _ensure_secret_key() -> None:
    if settings.secret_key and settings.secret_key != _PLACEHOLDER_SECRET:
        return

    new_key = secrets.token_hex(32)
    env_path = BASE_DIR / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        out = [ln for ln in lines if not ln.strip().startswith("SECRET_KEY=")]
        out.append(f"SECRET_KEY={new_key}")
        env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    except OSError:
        # 文件不可写也不影响本次运行，只是重启后会重新生成（旧票失效）
        pass
    settings.secret_key = new_key


_ensure_secret_key()
