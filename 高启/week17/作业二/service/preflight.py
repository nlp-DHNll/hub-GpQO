"""只检查配置完整性，不探测云端、不暴露配置值。"""
import config


def check_configuration(requires_vision: bool = False) -> dict:
    """返回缺少的配置名称；齐全不代表鉴权、网络或余额已经验证。"""
    key, _, model = config.openai_env()
    checks = {"OPENAI_API_KEY": bool(key.strip()), "OPENAI_MODEL": bool(model.strip()),
              "DOUBAO_API_KEY": bool(config.env_api_key().strip()),
              "DASHSCOPE_API_KEY": bool(config.jev_api_key().strip())}
    for name in ("UPSTREAM_HOST", "UPSTREAM_PATH", "UPSTREAM_MODEL", "DEFAULT_VOICE", "JEV_URL", "JEV_MODEL"):
        checks[name] = bool(config._setting(name).strip())
    if requires_vision:
        vision_key, _, vision_model = config.vision_env()
        checks.update(VISION_MODEL=bool(vision_model.strip()), VISION_API_KEY=bool(vision_key.strip()))
    missing = [name for name, present in checks.items() if not present]
    return {"ok": True, "ready": not missing, "checks": checks, "missing": missing,
            "note": "仅检查配置是否齐全，尚未验证服务鉴权、额度和网络。"}
