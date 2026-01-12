from __future__ import annotations

import calendar
from datetime import datetime, date

from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user

from app.extensions import db 
from app.models import (
    Sector, User,
    NursingMonthlySchedule, NursingMonthlyMember, 
    NursingMonthlyCell, NursingDailyOverride
)

# CORREÇÃO: Nome alterado para "nursing_api" para evitar conflito com a interface (nursing_ui)
bp = Blueprint("nursing_api", __name__, url_prefix="/api/nursing")

# ==========================
# Constantes / Nomenclaturas
# ==========================
DAY_STATUS = {"OK", "FALTA", "ATESTADO", "TROCA", "REMANEJADO", "EXTRA", "PENDENTE"}
VALID_SHIFTS = {"D", "N", "M", "T", "MT"}
WORK_PATTERNS = {
    "12X36_D_IMPAR", "12X36_D_PAR",
    "12X36_N_IMPAR", "12X36_N_PAR",
    "MT_M", "MT_T"
}

# ==========================
# Helpers (Internos)
# ==========================
def _require_manager() -> bool:
    return getattr(current_user, "role", "") in ("manager", "admin")

def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]

def _is_weekday(year: int, month: int, day: int) -> bool:
    return date(year, month, day).weekday() <= 4

def _pattern_should_work(pattern: str, year: int, month: int, day: int) -> tuple[bool, str | None]:
    pattern = (pattern or "").strip().upper()
    if pattern == "12X36_D_IMPAR": return (day % 2 == 1, "D")
    if pattern == "12X36_D_PAR":   return (day % 2 == 0, "D")
    if pattern == "12X36_N_IMPAR": return (day % 2 == 1, "N")
    if pattern == "12X36_N_PAR":   return (day % 2 == 0, "N")
    if pattern == "MT_M":          return (_is_weekday(year, month, day), "M")
    if pattern == "MT_T":          return (_is_weekday(year, month, day), "T")
    return (False, None)

# ==========================
# Endpoints da API
# ==========================

@bp.get("/sectors")
@login_required
def list_sectors():
    sectors = Sector.query.filter_by(active=True).order_by(Sector.name.asc()).all()
    return jsonify([{"id": s.id, "name": s.name} for s in sectors])

@bp.post("/sectors")
@login_required
def create_sector():
    if not _require_manager(): return jsonify({"error": "Acesso negado"}), 403
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    if not name: return jsonify({"error": "Nome obrigatório"}), 400
    if Sector.query.filter_by(name=name).first(): return jsonify({"error": "Já existe"}), 409
    s = Sector(name=name, active=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({"id": s.id, "name": s.name})

@bp.get("/monthly/<int:schedule_id>")
@login_required
def get_monthly(schedule_id: int):
    sched = NursingMonthlySchedule.query.get_or_404(schedule_id)
    if not _require_manager() and sched.status != "published":
        return jsonify({"error": "Não publicado"}), 403
    
    members = NursingMonthlyMember.query.filter_by(schedule_id=sched.id, active=True).all()
    cells = NursingMonthlyCell.query.filter_by(schedule_id=sched.id).all()
    
    member_rows = []
    for m in sorted(members, key=lambda x: (x.role, x.position)):
        u = User.query.get(m.user_id)
        member_rows.append({
            "id": m.id, "user_id": m.user_id, "name": u.nome if u else "Desconhecido",
            "role": m.role, "position": m.position, "work_pattern": getattr(m, "work_pattern", None)
        })

    cell_map = {f"{c.day}:{c.shift}:{c.role}:{c.position}": c.planned_user_id for c in cells}
    return jsonify({
        "schedule": {"id": sched.id, "year": sched.year, "month": sched.month}, 
        "members": member_rows, 
        "cells": cell_map
    })

@bp.post("/daily/override")
@login_required
def set_daily_override():
    data = request.get_json(force=True) or {}
    try:
        dt = date.fromisoformat(data.get("date"))
        sector_id = int(data.get("sector_id"))
        shift = data.get("shift").upper()
    except:
        return jsonify({"error": "Dados inválidos"}), 400

    ov = NursingDailyOverride.query.filter_by(
        sector_id=sector_id, date=dt, shift=shift, 
        role=data.get("role"), position=data.get("position")
    ).first()

    if not ov:
        ov = NursingDailyOverride(
            sector_id=sector_id, date=dt, shift=shift,
            role=data.get("role"), position=data.get("position"),
            created_by_id=current_user.id
        )
        db.session.add(ov)

    ov.status = data.get("status", "OK").upper()
    ov.actual_user_id = data.get("actual_user_id")
    ov.notes = data.get("notes")
    
    db.session.commit()
    return jsonify({"ok": True})