import math
from datetime import datetime, timezone
from flask_login import UserMixin
from . import db


class User(db.Model, UserMixin):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default='student')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class Equipment(db.Model):
    __tablename__ = 'equipment'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50))
    state = db.Column(db.String(20), default='idle')
    service_rate = db.Column(db.Float, default=1.0)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class QueueEntry(db.Model):
    __tablename__ = 'queue_entries'
    id = db.Column(db.Integer, primary_key=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey('equipment.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    status = db.Column(db.String(20), default='waiting')
    position_in_queue = db.Column(db.Integer, default=0)
    estimated_wait = db.Column(db.Float, default=0.0)
    requested_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', backref='queue_entries')
    equipment = db.relationship('Equipment', backref='queue_entries')


class UsageHistory(db.Model):
    __tablename__ = 'usage_history'
    id = db.Column(db.Integer, primary_key=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey('equipment.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=True)
    duration_minutes = db.Column(db.Float, default=0.0)

    user = db.relationship('User', backref='usage_history')
    equipment = db.relationship('Equipment', backref='usage_history')


class StateTransition(db.Model):
    __tablename__ = 'state_transitions'
    id = db.Column(db.Integer, primary_key=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey('equipment.id', ondelete='CASCADE'), nullable=False)
    from_state = db.Column(db.String(20))
    to_state = db.Column(db.String(20))
    transitioned_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    triggered_by = db.Column(db.String(50))

    equipment = db.relationship('Equipment', backref='state_transitions')


VALID_TRANSITIONS = {
    'idle': ['busy', 'unavailable'],
    'busy': ['idle', 'unavailable'],
    'unavailable': ['idle']
}


def transition_equipment_state(equipment_id, new_state, triggered_by='system'):
    equip = Equipment.query.get(equipment_id)
    if not equip:
        return False, 'Equipment not found'
    current_state = equip.state
    if new_state not in VALID_TRANSITIONS.get(current_state, []):
        return False, f'Invalid transition: {current_state} -> {new_state}'
    equip.state = new_state
    transition = StateTransition(
        equipment_id=equipment_id,
        from_state=current_state,
        to_state=new_state,
        triggered_by=triggered_by
    )
    db.session.add(transition)
    db.session.commit()
    return True, f'Transition successful: {current_state} -> {new_state}'


def mm1_metrics(arrival_rate, service_rate):
    lam = arrival_rate
    mu = service_rate
    if mu <= lam:
        return {'stable': False, 'message': 'System unstable: arrival rate >= service rate'}
    rho = lam / mu
    L = rho / (1 - rho)
    Lq = (rho ** 2) / (1 - rho)
    W = 1 / (mu - lam)
    Wq = rho / (mu - lam)
    P0 = 1 - rho
    return {
        'stable': True, 'model': 'M/M/1',
        'arrival_rate': lam, 'service_rate': mu,
        'utilization': round(rho, 4),
        'avg_in_system': round(L, 4),
        'avg_in_queue': round(Lq, 4),
        'avg_time_in_system': round(W, 4),
        'avg_wait_time': round(Wq, 4),
        'prob_empty': round(P0, 4)
    }


def mmc_metrics(arrival_rate, service_rate, c):
    lam = arrival_rate
    mu = service_rate
    rho = lam / (c * mu)
    if rho >= 1:
        return {'stable': False, 'message': 'System unstable: traffic intensity >= 1'}
    sum_part = sum([(c * rho) ** n / math.factorial(n) for n in range(c)])
    last_part = ((c * rho) ** c) / (math.factorial(c) * (1 - rho))
    P0 = 1.0 / (sum_part + last_part)
    Pc = ((c * rho) ** c / math.factorial(c)) * (1 / (1 - rho)) * P0
    Lq = Pc * rho / (1 - rho)
    Wq = Lq / lam
    W = Wq + 1 / mu
    L = lam * W
    return {
        'stable': True, 'model': 'M/M/c',
        'servers': c, 'arrival_rate': lam, 'service_rate': mu,
        'utilization': round(rho, 4),
        'avg_in_system': round(L, 4),
        'avg_in_queue': round(Lq, 4),
        'avg_time_in_system': round(W, 4),
        'avg_wait_time': round(Wq, 4),
        'prob_empty': round(P0, 4),
        'prob_queuing': round(Pc, 4)
    }
