from __future__ import annotations

import os
from flask import Flask
from dotenv import load_dotenv

from .config import Config
from .extensions import db, login_manager, csrf

# ✅ Labels PT-BR para roles
ROLE_LABELS = {
    "staff": "Staff",
    "technician": "Técnico",
    "nurse": "Enfermeiro",
    "manager": "Gerência",
    "admin": "Admin",
}

def create_app() -> Flask:
    load_dotenv()

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config())

    # 1) Pastas e Configurações
    os.makedirs(app.instance_path, exist_ok=True)
    upload_folder = app.config.get("UPLOAD_FOLDER") or os.path.join(app.instance_path, "uploads")
    app.config["UPLOAD_FOLDER"] = upload_folder
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # 2) Inicialização
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .models.user import User
    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return User.query.get(int(user_id))
        except Exception:
            return None

    login_manager.login_view = "auth.login"

    @app.context_processor
    def inject_globals():
        return dict(ROLE_LABELS=ROLE_LABELS)

    # --- REGISTRO DE BLUEPRINTS ---
    
    # Imports de Rotas Gerais
    from .blueprints.settings import bp as settings_bp
    from .blueprints.main.routes import main_bp
    from .blueprints.auth.routes import auth_bp
    from .blueprints.docs.routes import docs_bp
    from .blueprints.indicators.routes import indicators_bp
    from .blueprints.swaps.routes import swaps_bp
    from .blueprints.sick_notes.routes import sick_notes_bp
    from .blueprints.announcements.routes import bp as announcements_bp
    
    # Escalas (Corrigido caminho p/ coincidir com o arquivo existente)
    from .blueprints.scales.routes import bp as scales_bp

    # --- UNIFICAÇÃO DE ENFERMAGEM (Nursing) ---
    # Para evitar conflito de nome "nursing_ui", importamos apenas um BP
    # que deve conter tanto as rotas da UI quanto as rotas da API.
    try:
        from .blueprints.nursing_ui import bp as nursing_bp
    except ImportError:
        from .blueprints.nursing.routes import bp as nursing_bp

    # Registro (Apenas uma vez cada variável para evitar conflitos)
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(docs_bp)
    app.register_blueprint(scales_bp)
    app.register_blueprint(indicators_bp)
    app.register_blueprint(swaps_bp)
    app.register_blueprint(sick_notes_bp)
    app.register_blueprint(announcements_bp)
    app.register_blueprint(settings_bp)
    
    # Registro Único de Enfermagem
    app.register_blueprint(nursing_bp)

    with app.app_context():
        from . import models
        db.create_all()

    from .seed import seed_command
    app.cli.add_command(seed_command)

    return app