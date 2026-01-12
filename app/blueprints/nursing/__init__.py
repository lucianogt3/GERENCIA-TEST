from __future__ import annotations

import calendar
from datetime import datetime, date
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from .routes import bp  # noqa: F401

# ATENÃ‡ÃƒO: aqui sÃ£o 3 pontos (...) porque estamos em app/blueprints/nursing/
from ...extensions import db
from ...models import (
    Sector, User,
    NursingMonthlySchedule, NursingMonthlyMember, NursingMonthlyCell, NursingDailyOverride
)

bp = Blueprint("scales", __name__, url_prefix="/scales")

# Status vÃ¡lidos para o override diÃ¡rio
DAY_STATUS = {
    "OK",
    "FALTA",
    "ATESTADO",
    "FOLGA",
    "LICENCA",
    "REMANEJAMENTO",
    "EXTRA",
    "COBERTURA",
}


def _require_manager() -> bool:
    return getattr(current_user, "role", "") in ("manager", "admin")


@bp.get("/sectors")
@login_required
def list_sectors():
    sectors = Sector.query.filter_by(active=True).order_by(Sector.name.asc()).all()
    return jsonify([{"id": s.id, "name": s.name} for s in sectors])


@bp.post("/sectors")
@login_required
def create_sector():
    if not _require_manager():
        return jsonify({"error": "Sem permissÃ£o"}), 403

    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Nome do setor Ã© obrigatÃ³rio"}), 400

    exists = Sector.query.filter_by(name=name).first()
    if exists:
        return jsonify({"error": "Setor jÃ¡ existe"}), 409

    s = Sector(name=name, active=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({"id": s.id, "name": s.name})


@bp.post("/monthly")
@login_required
def create_or_get_monthly():
    """
    GerÃªncia cria (ou busca) escala mensal por setor/ano/mÃªs.
    """
    if not _require_manager():
        return jsonify({"error": "Sem permissÃ£o"}), 403

    data = request.get_json(force=True) or {}
    sector_id = int(data.get("sector_id") or 0)
    year = int(data.get("year") or 0)
    month = int(data.get("month") or 0)

    if not sector_id or not year or month < 1 or month > 12:
        return jsonify({"error": "sector_id/ano/mÃªs invÃ¡lidos"}), 400

    sched = NursingMonthlySchedule.query.filter_by(
        sector_id=sector_id, year=year, month=month
    ).first()

    if not sched:
        sched = NursingMonthlySchedule(
            sector_id=sector_id, year=year, month=month,
            status="draft",
            created_by_id=getattr(current_user, "id", None)
        )
        db.session.add(sched)
        db.session.commit()

    return jsonify({
        "id": sched.id,
        "sector_id": sched.sector_id,
        "year": sched.year,
        "month": sched.month,
        "status": sched.status
    })


@bp.get("/monthly/<int:schedule_id>")
@login_required
def get_monthly(schedule_id: int):
    """
    Retorna estrutura para montar a grade:
    - dias do mÃªs
    - membros (linhas)
    - cÃ©lulas planejadas
    """
    sched = NursingMonthlySchedule.query.get_or_404(schedule_id)
    sector = Sector.query.get(sched.sector_id)

    # se Não for gerente/admin, sÃ³ deixa ver se publicado
    if getattr(current_user, "role", "") not in ("manager", "admin") and sched.status != "published":
        return jsonify({"error": "Escala Não publicada"}), 403

    days_in_month = calendar.monthrange(sched.year, sched.month)[1]
    members = NursingMonthlyMember.query.filter_by(schedule_id=sched.id, active=True).all()
    cells = NursingMonthlyCell.query.filter_by(schedule_id=sched.id).all()

    member_rows = []
    for m in sorted(members, key=lambda x: (x.role, x.position)):
        u = User.query.get(m.user_id)
        member_rows.append({
            "id": m.id,
            "user_id": m.user_id,
            "name": getattr(u, "nome", None) if u else f"User {m.user_id}",
            "role": m.role,
            "position": m.position,
        })

    cell_map = {}
    for c in cells:
        key = f"{c.day}:{c.shift}:{c.role}:{c.position}"
        cell_map[key] = c.planned_user_id

    return jsonify({
        "schedule": {
            "id": sched.id,
            "sector": {"id": sector.id, "name": sector.name} if sector else None,
            "year": sched.year,
            "month": sched.month,
            "status": sched.status,
            "days_in_month": days_in_month
        },
        "members": member_rows,
        "cells": cell_map
    })


@bp.post("/monthly/<int:schedule_id>/members")
@login_required
def upsert_member(schedule_id: int):
    """
    GerÃªncia: adiciona colaborador como linha da grade (role + position).
    """
    if not _require_manager():
        return jsonify({"error": "Sem permissÃ£o"}), 403

    sched = NursingMonthlySchedule.query.get_or_404(schedule_id)
    if sched.status != "draft":
        return jsonify({"error": "Escala Não estÃ¡ em rascunho"}), 400

    data = request.get_json(force=True) or {}
    user_id = int(data.get("user_id") or 0)
    role = (data.get("role") or "").strip().lower()  # tecnico / enfermeiro
    position = int(data.get("position") or 0)

    if not user_id or role not in ("tecnico", "enfermeiro") or position <= 0:
        return jsonify({"error": "Dados invÃ¡lidos"}), 400

    u = User.query.get(user_id)
    if not u:
        return jsonify({"error": "UsuÃ¡rio Não encontrado"}), 404

    m = NursingMonthlyMember.query.filter_by(schedule_id=sched.id, user_id=user_id).first()
    if not m:
        m = NursingMonthlyMember(
            schedule_id=sched.id,
            user_id=user_id,
            role=role,
            position=position,
            active=True
        )
        db.session.add(m)
    else:
        m.role = role
        m.position = position
        m.active = True

    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/monthly/<int:schedule_id>/cell")
@login_required
def set_monthly_cell(schedule_id: int):
    """
    GerÃªncia: define cÃ©lula planejada (dia + turno + role + position -> planned_user_id).
    """
    if not _require_manager():
        return jsonify({"error": "Sem permissÃ£o"}), 403

    sched = NursingMonthlySchedule.query.get_or_404(schedule_id)
    if sched.status != "draft":
        return jsonify({"error": "Escala Não estÃ¡ em rascunho"}), 400

    data = request.get_json(force=True) or {}
    day = int(data.get("day") or 0)
    shift = (data.get("shift") or "").strip().upper()
    role = (data.get("role") or "").strip().lower()
    position = int(data.get("position") or 0)
    planned_user_id = data.get("planned_user_id")
    planned_user_id = int(planned_user_id) if planned_user_id else None

    days_in_month = calendar.monthrange(sched.year, sched.month)[1]
    if day < 1 or day > days_in_month:
        return jsonify({"error": "Dia invÃ¡lido"}), 400
    if shift not in ("D", "N", "M", "T", "MT"):
        return jsonify({"error": "Turno invÃ¡lido"}), 400
    if role not in ("tecnico", "enfermeiro"):
        return jsonify({"error": "Role invÃ¡lida"}), 400
    if position <= 0:
        return jsonify({"error": "PosiÃ§Ã£o invÃ¡lida"}), 400

    cell = NursingMonthlyCell.query.filter_by(
        schedule_id=sched.id, day=day, shift=shift, role=role, position=position
    ).first()

    if not cell:
        cell = NursingMonthlyCell(
            schedule_id=sched.id,
            day=day,
            shift=shift,
            role=role,
            position=position,
            planned_user_id=planned_user_id
        )
        db.session.add(cell)
    else:
        cell.planned_user_id = planned_user_id

    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/monthly/<int:schedule_id>/publish")
@login_required
def publish_monthly(schedule_id: int):
    if not _require_manager():
        return jsonify({"error": "Sem permissÃ£o"}), 403

    sched = NursingMonthlySchedule.query.get_or_404(schedule_id)
    sched.status = "published"
    sched.published_at = datetime.utcnow()
    sched.published_by_id = getattr(current_user, "id", None)
    db.session.commit()
    return jsonify({"ok": True})


# --------------------------
# Escala Diária(enfermeiro)
# --------------------------

@bp.get("/daily")
@login_required
def get_daily_view():
    """
    Retorna Escala Diáriaconsolidada:
    - pega plano mensal (cells do dia/turno)
    - aplica override (daily_overrides) se houver
    """
    sector_id = int(request.args.get("sector_id") or 0)
    dt_str = request.args.get("date") or ""
    shift = (request.args.get("shift") or "").strip().upper()

    if not sector_id or not dt_str or shift not in ("D", "N", "M", "T", "MT"):
        return jsonify({"error": "ParÃ¢metros invÃ¡lidos"}), 400

    try:
        dt = date.fromisoformat(dt_str)
    except ValueError:
        return jsonify({"error": "Data invÃ¡lida (use YYYY-MM-DD)"}), 400

    sched = NursingMonthlySchedule.query.filter_by(
        sector_id=sector_id, year=dt.year, month=dt.month, status="published"
    ).first()
    if not sched:
        return jsonify({"error": "Escala mensal Não publicada para este setor/mÃªs"}), 404

    day = dt.day

    monthly_cells = NursingMonthlyCell.query.filter_by(
        schedule_id=sched.id, day=day, shift=shift
    ).all()

    overrides = NursingDailyOverride.query.filter_by(
        sector_id=sector_id, date=dt, shift=shift
    ).all()
    ov_map = {(o.role, o.position): o for o in overrides}

    rows = []
    for c in sorted(monthly_cells, key=lambda x: (x.role, x.position)):
        planned_u = User.query.get(c.planned_user_id) if c.planned_user_id else None
        ov = ov_map.get((c.role, c.position))

        if ov:
            actual_u = User.query.get(ov.actual_user_id) if ov.actual_user_id else None
            rows.append({
                "role": c.role,
                "position": c.position,
                "planned_user": {"id": planned_u.id, "name": planned_u.nome} if planned_u else None,
                "actual_user": {"id": actual_u.id, "name": actual_u.nome} if actual_u else None,
                "status": ov.status,
                "from_sector_id": ov.from_sector_id,
                "extra_type": ov.extra_type,
                "comp_day": ov.comp_day.isoformat() if ov.comp_day else None,
                "notes": ov.notes,
            })
        else:
            rows.append({
                "role": c.role,
                "position": c.position,
                "planned_user": {"id": planned_u.id, "name": planned_u.nome} if planned_u else None,
                "actual_user": None,
                "status": "OK",
                "from_sector_id": None,
                "extra_type": None,
                "comp_day": None,
                "notes": None,
            })

    return jsonify({
        "schedule_id": sched.id,
        "sector_id": sector_id,
        "date": dt.isoformat(),
        "shift": shift,
        "rows": rows
    })


@bp.post("/daily/override")
@login_required
def set_daily_override():
    """
    Enfermeiro registra mudanÃ§as:
    - falta
    - atestado pendente
    - remanejamento
    - extra/folga
    """
    data = request.get_json(force=True) or {}

    sector_id = int(data.get("sector_id") or 0)
    dt_str = data.get("date") or ""
    shift = (data.get("shift") or "").strip().upper()

    role = (data.get("role") or "").strip().lower()
    position = int(data.get("position") or 0)

    status = (data.get("status") or "OK").strip().upper()

    planned_user_id = data.get("planned_user_id")
    planned_user_id = int(planned_user_id) if planned_user_id else None

    actual_user_id = data.get("actual_user_id")
    actual_user_id = int(actual_user_id) if actual_user_id else None

    from_sector_id = data.get("from_sector_id")
    from_sector_id = int(from_sector_id) if from_sector_id else None

    extra_type = (data.get("extra_type") or "").strip().upper() or None
    comp_day = data.get("comp_day")
    comp_day = date.fromisoformat(comp_day) if comp_day else None

    notes = (data.get("notes") or "").strip() or None

    if not sector_id or shift not in ("D", "N", "M", "T", "MT"):
        return jsonify({"error": "Setor/turno invÃ¡lidos"}), 400
    if role not in ("tecnico", "enfermeiro") or position <= 0:
        return jsonify({"error": "Role/posiÃ§Ã£o invÃ¡lidos"}), 400

    try:
        dt = date.fromisoformat(dt_str)
    except ValueError:
        return jsonify({"error": "Data invÃ¡lida (use YYYY-MM-DD)"}), 400

    if status not in DAY_STATUS:
        return jsonify({"error": "Status invÃ¡lido"}), 400

    sched = NursingMonthlySchedule.query.filter_by(
        sector_id=sector_id, year=dt.year, month=dt.month, status="published"
    ).first()
    if not sched:
        return jsonify({"error": "Escala mensal Não publicada para este setor/mÃªs"}), 404

    ov = NursingDailyOverride.query.filter_by(
        sector_id=sector_id, date=dt, shift=shift, role=role, position=position
    ).first()

    if not ov:
        ov = NursingDailyOverride(
            schedule_id=sched.id,
            sector_id=sector_id,
            date=dt,
            shift=shift,
            role=role,
            position=position,
            created_by_id=getattr(current_user, "id", None),
        )
        db.session.add(ov)

    ov.planned_user_id = planned_user_id
    ov.actual_user_id = actual_user_id
    ov.status = status
    ov.from_sector_id = from_sector_id
    ov.extra_type = extra_type
    ov.comp_day = comp_day
    ov.notes = notes

    db.session.commit()
    return jsonify({"ok": True})



