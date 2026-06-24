from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from sqlalchemy import func
from . import db
from .auth import admin_required
from .models import User, Equipment, QueueEntry, UsageHistory, StateTransition, transition_equipment_state, mm1_metrics, mmc_metrics

views = Blueprint('views', __name__)


def iso_or_none(dt):
    return dt.isoformat() if dt else None


@views.route('/')
def home():
    return render_template('index.html')


@views.route('/api/equipment', methods=['GET'])
@login_required
def get_all_equipment():
    equipment = Equipment.query.order_by(Equipment.name).all()
    result = []
    for eq in equipment:
        queue_length = QueueEntry.query.filter(
            QueueEntry.equipment_id == eq.id,
            QueueEntry.status == 'waiting'
        ).count()
        result.append({
            'id': eq.id,
            'name': eq.name,
            'category': eq.category,
            'state': eq.state,
            'service_rate': eq.service_rate,
            'queue_length': queue_length,
            'created_at': iso_or_none(eq.created_at),
            'updated_at': iso_or_none(eq.updated_at)
        })
    return jsonify(result)


@views.route('/api/equipment', methods=['POST'])
@admin_required
def create_equipment():
    data = request.get_json()
    name = data.get('name', '').strip()
    category = data.get('category', '').strip()
    service_rate = data.get('service_rate', 1.0)

    if not name:
        return jsonify({'error': 'Equipment name required'}), 400

    equip = Equipment(name=name, category=category, service_rate=service_rate)
    db.session.add(equip)
    db.session.commit()
    return jsonify({'message': 'Equipment created', 'id': equip.id}), 201


@views.route('/api/equipment/<int:eid>', methods=['PUT'])
@admin_required
def update_equipment(eid):
    data = request.get_json()
    equip = Equipment.query.get_or_404(eid)

    if 'name' in data:
        equip.name = data['name']
    if 'category' in data:
        equip.category = data['category']
    if 'service_rate' in data:
        equip.service_rate = data['service_rate']

    db.session.commit()
    return jsonify({'message': 'Equipment updated'})


@views.route('/api/equipment/<int:eid>', methods=['DELETE'])
@admin_required
def delete_equipment(eid):
    equip = Equipment.query.get_or_404(eid)
    db.session.delete(equip)
    db.session.commit()
    return jsonify({'message': 'Equipment deleted'})


@views.route('/api/equipment/<int:eid>/transition', methods=['POST'])
@admin_required
def change_state(eid):
    data = request.get_json()
    new_state = data.get('new_state', '')
    triggered_by = current_user.username
    success, msg = transition_equipment_state(eid, new_state, triggered_by)
    if success:
        return jsonify({'message': msg})
    return jsonify({'error': msg}), 400


@views.route('/api/equipment/<int:eid>/transitions', methods=['GET'])
@login_required
def get_transitions(eid):
    transitions = StateTransition.query.filter_by(equipment_id=eid)\
        .order_by(StateTransition.transitioned_at.desc()).limit(50).all()
    return jsonify([{
        'id': t.id,
        'equipment_id': t.equipment_id,
        'from_state': t.from_state,
        'to_state': t.to_state,
        'transitioned_at': iso_or_none(t.transitioned_at),
        'triggered_by': t.triggered_by
    } for t in transitions])


@views.route('/api/equipment/<int:eid>/request', methods=['POST'])
@login_required
def request_equipment(eid):
    user_id = current_user.id
    equip = Equipment.query.get(eid)

    if not equip:
        return jsonify({'error': 'Equipment not found'}), 404
    if equip.state == 'unavailable':
        return jsonify({'error': 'Equipment is currently unavailable'}), 400

    already = QueueEntry.query.filter_by(
        equipment_id=eid, user_id=user_id, status='waiting'
    ).first()
    if already:
        return jsonify({'error': 'You are already in queue for this equipment'}), 400

    queue_len = QueueEntry.query.filter_by(equipment_id=eid, status='waiting').count()

    if equip.state == 'idle' and queue_len == 0:
        transition_equipment_state(eid, 'busy', current_user.username)
        entry = QueueEntry(
            equipment_id=eid, user_id=user_id,
            status='in_service', position_in_queue=0, estimated_wait=0,
            started_at=datetime.now(timezone.utc)
        )
        db.session.add(entry)
        usage = UsageHistory(equipment_id=eid, user_id=user_id, start_time=datetime.now(timezone.utc))
        db.session.add(usage)
        db.session.commit()
        return jsonify({'message': 'Equipment assigned directly', 'status': 'in_service', 'wait_time': 0})

    position = queue_len + 1
    estimated_wait = position / equip.service_rate

    entry = QueueEntry(
        equipment_id=eid, user_id=user_id,
        status='waiting', position_in_queue=position, estimated_wait=estimated_wait
    )
    db.session.add(entry)
    db.session.commit()

    return jsonify({
        'message': 'Added to queue',
        'status': 'waiting',
        'position': position,
        'estimated_wait_minutes': round(estimated_wait * 60, 1)
    })


@views.route('/api/equipment/<int:eid>/release', methods=['POST'])
@login_required
def release_equipment(eid):
    user_id = current_user.id

    entry = QueueEntry.query.filter_by(
        equipment_id=eid, user_id=user_id, status='in_service'
    ).first()
    if entry:
        entry.status = 'completed'
        entry.completed_at = datetime.now(timezone.utc)

    usage = UsageHistory.query.filter_by(
        equipment_id=eid, user_id=user_id, end_time=None
    ).first()
    if usage:
        now = datetime.now(timezone.utc)
        usage.end_time = now
        start_time = usage.start_time
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        usage.duration_minutes = (now - start_time).total_seconds() / 60.0

    next_entry = QueueEntry.query.filter_by(
        equipment_id=eid, status='waiting'
    ).order_by(QueueEntry.requested_at).first()

    if next_entry:
        next_entry.status = 'in_service'
        next_entry.started_at = datetime.now(timezone.utc)
        new_usage = UsageHistory(
            equipment_id=eid, user_id=next_entry.user_id,
            start_time=datetime.now(timezone.utc)
        )
        db.session.add(new_usage)

        waiting = QueueEntry.query.filter_by(equipment_id=eid, status='waiting').all()
        for w in waiting:
            w.position_in_queue -= 1
    else:
        transition_equipment_state(eid, 'idle', 'system')

    db.session.commit()
    return jsonify({'message': 'Equipment released'})


@views.route('/api/equipment/<int:eid>/queue', methods=['GET'])
@login_required
def get_queue(eid):
    entries = QueueEntry.query.filter(
        QueueEntry.equipment_id == eid,
        QueueEntry.status.in_(['waiting', 'in_service'])
    ).order_by(QueueEntry.position_in_queue).all()

    return jsonify([{
        'id': e.id,
        'equipment_id': e.equipment_id,
        'user_id': e.user_id,
        'username': User.query.get(e.user_id).username if User.query.get(e.user_id) else None,
        'status': e.status,
        'position_in_queue': e.position_in_queue,
        'estimated_wait': e.estimated_wait,
        'requested_at': iso_or_none(e.requested_at),
        'started_at': iso_or_none(e.started_at),
        'completed_at': iso_or_none(e.completed_at)
    } for e in entries])


@views.route('/api/analytics/queue-metrics', methods=['GET'])
@login_required
def queue_metrics():
    equipment = Equipment.query.all()
    results = []
    for eq in equipment:
        one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
        arrivals = QueueEntry.query.filter(
            QueueEntry.equipment_id == eq.id,
            QueueEntry.requested_at >= one_hour_ago
        ).count()
        arrival_rate = arrivals / 1.0
        if arrival_rate > 0:
            metrics = mm1_metrics(arrival_rate, eq.service_rate)
        else:
            metrics = {'stable': True, 'utilization': 0, 'avg_wait_time': 0, 'message': 'No traffic'}
        metrics['equipment_id'] = eq.id
        metrics['equipment_name'] = eq.name
        results.append(metrics)
    return jsonify(results)


@views.route('/api/analytics/mmc', methods=['POST'])
@login_required
def mmc_analysis():
    data = request.get_json()
    arrival_rate = data.get('arrival_rate', 1)
    service_rate = data.get('service_rate', 2)
    servers = data.get('servers', 1)
    if servers == 1:
        result = mm1_metrics(arrival_rate, service_rate)
    else:
        result = mmc_metrics(arrival_rate, service_rate, servers)
    return jsonify(result)


@views.route('/api/dashboard', methods=['GET'])
@login_required
def dashboard():
    total_equip = Equipment.query.count()
    state_counts = {}
    for state in ['idle', 'busy', 'unavailable']:
        state_counts[state] = Equipment.query.filter_by(state=state).count()
    total_waiting = QueueEntry.query.filter_by(status='waiting').count()
    total_in_service = QueueEntry.query.filter_by(status='in_service').count()

    today = datetime.now(timezone.utc).date()
    today_completed = QueueEntry.query.filter(
        QueueEntry.status == 'completed',
        func.date(QueueEntry.completed_at) == today
    ).count()

    today_usages = UsageHistory.query.filter(
        UsageHistory.end_time.isnot(None),
        func.date(UsageHistory.start_time) == today
    ).all()
    avg_duration = 0
    if today_usages:
        avg_duration = sum(u.duration_minutes or 0 for u in today_usages) / len(today_usages)

    return jsonify({
        'total_equipment': total_equip,
        'state_counts': state_counts,
        'total_waiting': total_waiting,
        'total_in_service': total_in_service,
        'today_completed': today_completed,
        'avg_duration_minutes': round(avg_duration, 2)
    })


@views.route('/api/history', methods=['GET'])
@login_required
def usage_history():
    equipment_id = request.args.get('equipment_id')
    days = request.args.get('days', 7, type=int)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    query = UsageHistory.query.join(User).join(Equipment).filter(UsageHistory.start_time >= cutoff)
    if equipment_id:
        query = query.filter(UsageHistory.equipment_id == equipment_id)
    query = query.order_by(UsageHistory.start_time.desc()).limit(100)

    history = query.with_entities(
        UsageHistory, User.username, Equipment.name
    ).all()

    return jsonify([{
        'id': h.UsageHistory.id,
        'equipment_id': h.UsageHistory.equipment_id,
        'user_id': h.UsageHistory.user_id,
        'username': h.username,
        'equipment_name': h.name,
        'start_time': iso_or_none(h.UsageHistory.start_time),
        'end_time': iso_or_none(h.UsageHistory.end_time),
        'duration_minutes': h.UsageHistory.duration_minutes or 0
    } for h in history])


@views.route('/api/analytics/performance', methods=['GET'])
@login_required
def performance_metrics():
    equipment = Equipment.query.all()
    result = []
    for eq in equipment:
        completed = UsageHistory.query.filter(
            UsageHistory.equipment_id == eq.id,
            UsageHistory.end_time.isnot(None)
        ).all()
        total_uses = len(completed)
        durations = [u.duration_minutes or 0 for u in completed]
        avg_dur = sum(durations) / len(durations) if durations else 0
        max_dur = max(durations) if durations else 0
        min_dur = min(durations) if durations else 0
        total_min = sum(durations)
        result.append({
            'id': eq.id,
            'name': eq.name,
            'state': eq.state,
            'total_uses': total_uses,
            'avg_duration': round(avg_dur, 2),
            'max_duration': round(max_dur, 2),
            'min_duration': round(min_dur, 2),
            'total_minutes': round(total_min, 2)
        })
    result.sort(key=lambda x: x['total_uses'], reverse=True)
    return jsonify(result)


@views.route('/api/fsm-diagram', methods=['GET'])
def fsm_diagram():
    return jsonify({
        'states': ['idle', 'busy', 'unavailable'],
        'transitions': [
            {'from': 'idle', 'to': 'busy', 'label': 'User request / Start service'},
            {'from': 'busy', 'to': 'idle', 'label': 'Release / Service complete'},
            {'from': 'idle', 'to': 'unavailable', 'label': 'Maintenance'},
            {'from': 'busy', 'to': 'unavailable', 'label': 'Emergency'},
            {'from': 'unavailable', 'to': 'idle', 'label': 'Repair complete'},
        ],
        'initial': 'idle'
    })
