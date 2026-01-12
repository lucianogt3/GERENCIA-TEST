from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Dict, List

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from app.extensions import db
from app.models import (
    Sector,
    User,
    NursingMonthlySchedule,
    NursingMonthlyMember,
    NursingMonthlyCell,
)

bp = Blueprint("nursing_ui", __name__, url_prefix="/nursing")

# ==========================================
# FUNÇÕES AUXILIARES (NÃO USE DECORADORES @BP AQUI)
# ==========================================

MONTHS_PT = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"
]

def month_name(m: int) -> str:
    """Retorna o nome do mês em português."""
    try:
        m = int(m)
        return MONTHS_PT[m - 1] if 1 <= m <= 12 else ""
    except:
        return ""

def _infer_member_role(u: User) -> str:
    """
    Detecta o cargo automaticamente do cadastro do usuário.
    Esta é uma função interna, não deve ter decorador @bp.
    """
    for attr in ("cargo", "job_title", "funcao", "profissao"):
        v = getattr(u, attr, None)
        if v: return str(v).strip()

    r = (getattr(u, "role", "") or "").lower()
    mapping = {
        "nurse": "Enfermeiro(a)",
        "staff": "Técnico(a)",
        "technician": "Técnico(a)",
        "manager": "Gerência",
        "admin": "Administrador"
    }
    return mapping.get(r, "Colaborador")

def _require_manager():
    """Verifica se o usuário atual é gerente ou admin."""
    if getattr(current_user, "role", "") not in ("manager", "admin"):
        abort(403)

def _month_nav(ano: int, mes: int):
    """Gera navegação de próximo/anterior."""
    prev_ano, prev_mes = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    next_ano, next_mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return prev_ano, prev_mes, next_ano, next_mes

def _build_days(ano: int, mes: int) -> List[Dict[str, Any]]:
    """Gera lista de dias do mês com flag de final de semana."""
    last_day = calendar.monthrange(ano, mes)[1]
    out = []
    for d in range(1, last_day + 1):
        wd = date(ano, mes, d).weekday()
        out.append({"day": d, "is_weekend": wd >= 5})
    return out

@bp.app_context_processor
def inject_globals():
    return {"month_name": month_name}

# ==========================================
# ROTAS DE VISUALIZAÇÃO
# ==========================================

@bp.get("/scales")
@login_required
def year_view():
    _require_manager()
    ano = int(request.args.get("ano") or date.today().year)
    months_list = []
    for m in range(1, 13):
        count = NursingMonthlySchedule.query.filter_by(year=ano, month=m).count()
        months_list.append({"num": m, "name": month_name(m), "active_scales_count": count})
    return render_template("nursing/years_view.html", ano=ano, months_list=months_list)

@bp.get("/scales/<int:ano>/<int:mes>")
@login_required
def month_details(ano: int, mes: int):
    _require_manager()
    schedules = NursingMonthlySchedule.query.filter_by(year=ano, month=mes).all()
    existing_scales = []
    used_sector_ids = set()

    for s in schedules:
        used_sector_ids.add(s.sector_id)
        sector = Sector.query.get(s.sector_id)
        prof_count = NursingMonthlyMember.query.filter_by(schedule_id=s.id, active=True).count()
        existing_scales.append({
            "id": s.id, "sector_id": s.sector_id, "prof_count": prof_count,
            "sector_name": sector.name if sector else f"Setor {s.sector_id}",
            "is_published": (s.status == "published")
        })

    all_sectors = Sector.query.filter_by(active=True).all()
    available_sectors = [s for s in all_sectors if s.id not in used_sector_ids]

    return render_template("nursing/month_details.html", ano=ano, mes=mes, 
                           existing_scales=existing_scales, available_sectors=available_sectors)

@bp.get("/scales/<int:ano>/<int:mes>/<int:sector_id>")
@login_required
def editor_view(ano: int, mes: int, sector_id: int):
    _require_manager()
    sched = NursingMonthlySchedule.query.filter_by(sector_id=sector_id, year=ano, month=mes).first_or_404()
    days = _build_days(ano, mes)
    prev_ano, prev_mes, next_ano, next_mes = _month_nav(ano, mes)
    
    members = NursingMonthlyMember.query.filter_by(schedule_id=sched.id, active=True).all()
    professionals = []
    for m in members:
        u = User.query.get(m.user_id)
        if u:
            professionals.append({"id": u.id, "name": u.nome, "role": m.role, "matricula": u.matricula})

    cell_map = {}
    cells = NursingMonthlyCell.query.filter_by(schedule_id=sched.id).all()
    for c in cells:
        cell_map.setdefault(c.planned_user_id, {})[c.day] = c.shift

    candidates = User.query.filter_by(status="active").order_by(User.nome).all()

    return render_template("nursing/scale_editor.html", ano=ano, mes=mes, days=days,
                           professionals=professionals, cell_map=cell_map,
                           active_sector_id=sector_id, active_sector=Sector.query.get(sector_id),
                           candidates=candidates, status=sched.status,
                           prev_ano=prev_ano, prev_mes=prev_mes, next_ano=next_ano, next_mes=next_mes)

# ==========================================
# AÇÕES (POST)
# ==========================================

@bp.post("/scales/create")
@login_required
def create_scale_action():
    _require_manager()
    ano = int(request.form.get("ano") or 0)
    mes = int(request.form.get("mes") or 0)
    sector_id = int(request.form.get("sector_id") or 0)
    
    if NursingMonthlySchedule.query.filter_by(sector_id=sector_id, year=ano, month=mes).first():
        flash("Escala já existe.", "warning")
    else:
        new_sched = NursingMonthlySchedule(sector_id=sector_id, year=ano, month=mes, status="draft")
        db.session.add(new_sched)
        db.session.commit()
        flash("Escala criada!", "success")
    return redirect(url_for("nursing_ui.month_details", ano=ano, mes=mes))

@bp.post("/scales/<int:ano>/<int:mes>/<int:sector_id>/members/add")
@login_required
def add_members_action(ano: int, mes: int, sector_id: int):
    """Adiciona membros com cargo automático e remove de escalas duplicadas."""
    _require_manager()
    sched = NursingMonthlySchedule.query.filter_by(sector_id=sector_id, year=ano, month=mes).first_or_404()
    user_ids = request.form.getlist("user_ids")

    if not user_ids:
        flash("Nenhum profissional selecionado.", "warning")
        return redirect(url_for("nursing_ui.editor_view", ano=ano, mes=mes, sector_id=sector_id))

    for uid in user_ids:
        u = User.query.get(int(uid))
        if not u: continue

        # REGRA: REMOVE DE OUTRO SETOR NO MESMO MÊS (VÍNCULO ÚNICO)
        old_vinc = db.session.query(NursingMonthlyMember).join(NursingMonthlySchedule).filter(
            NursingMonthlyMember.user_id == u.id,
            NursingMonthlyMember.active == True,
            NursingMonthlySchedule.year == ano,
            NursingMonthlySchedule.month == mes,
            NursingMonthlySchedule.id != sched.id
        ).first()

        if old_vinc:
            old_vinc.active = False
            # Opcional: Remove plantões planejados na escala antiga
            NursingMonthlyCell.query.filter_by(schedule_id=old_vinc.schedule_id, planned_user_id=u.id).delete()

        # ADICIONA OU REATIVA NA ESCALA ATUAL
        m = NursingMonthlyMember.query.filter_by(schedule_id=sched.id, user_id=u.id).first()
        cargo_auto = _infer_member_role(u)
        
        if not m:
            m = NursingMonthlyMember(
                schedule_id=sched.id, 
                user_id=u.id, 
                role=cargo_auto, 
                active=True
            )
            db.session.add(m)
        else:
            m.active = True
            m.role = cargo_auto

    db.session.commit()
    flash("Profissionais atualizados com sucesso!", "success")
    return redirect(url_for("nursing_ui.editor_view", ano=ano, mes=mes, sector_id=sector_id))