from flask import Blueprint, request, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import IntegrityError
from . import db
from .models import User

auth = Blueprint('auth', __name__)


def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({'error': 'Login required'}), 401
        if current_user.role != 'admin':
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated


@auth.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    username = data.get('username', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')

    if not username or not email or not password:
        return jsonify({'error': 'All fields required'}), 400

    user_count = User.query.count()
    role = 'admin' if user_count == 0 else 'student'

    try:
        pw_hash = generate_password_hash(password)
        new_user = User(username=username, email=email, password_hash=pw_hash, role=role)
        db.session.add(new_user)
        db.session.commit()
        return jsonify({'message': f'Registration successful with {role} role', 'user_id': new_user.id}), 201
    except IntegrityError:
        db.session.rollback()
        return jsonify({'error': 'Username or email already exists'}), 409


@auth.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username', '')
    password = data.get('password', '')

    user = User.query.filter_by(username=username).first()

    if user and check_password_hash(user.password_hash, password):
        login_user(user, remember=True)
        return jsonify({
            'message': 'Login successful',
            'user': {'id': user.id, 'username': user.username, 'role': user.role}
        })
    return jsonify({'error': 'Invalid credentials'}), 401


@auth.route('/api/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return jsonify({'message': 'Logged out'})


@auth.route('/api/me', methods=['GET'])
@login_required
def get_current_user():
    return jsonify({'id': current_user.id, 'username': current_user.username, 'role': current_user.role})


@auth.route('/api/change-password', methods=['POST'])
@login_required
def change_password():
    data = request.get_json()
    current_password = data.get('current_password', '')
    new_password = data.get('new_password', '')

    if not current_password or not new_password:
        return jsonify({'error': 'Both current and new password required'}), 400
    if len(new_password) < 4:
        return jsonify({'error': 'New password must be at least 4 characters'}), 400

    if not check_password_hash(current_user.password_hash, current_password):
        return jsonify({'error': 'Current password is incorrect'}), 401

    current_user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    return jsonify({'message': 'Password changed successfully'})


@auth.route('/api/reset-password', methods=['POST'])
def reset_password():
    data = request.get_json()
    username = data.get('username', '').strip()
    email = data.get('email', '').strip()
    new_password = data.get('new_password', '')

    if not username or not email or not new_password:
        return jsonify({'error': 'Username, email and new password required'}), 400
    if len(new_password) < 4:
        return jsonify({'error': 'New password must be at least 4 characters'}), 400

    user = User.query.filter_by(username=username, email=email).first()
    if not user:
        return jsonify({'error': 'No account found with this username and email'}), 404

    user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    return jsonify({'message': 'Password reset successful. You can now login with your new password.'})


@auth.route('/api/admin/reset-user-password', methods=['POST'])
@admin_required
def admin_reset_password():
    data = request.get_json()
    user_id = data.get('user_id')
    new_password = data.get('new_password', '')

    if not user_id or not new_password:
        return jsonify({'error': 'User ID and new password required'}), 400

    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'User not found'}), 404

    user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    return jsonify({'message': 'User password reset successful'})


@auth.route('/api/admin/users/<int:user_id>/role', methods=['PUT'])
@admin_required
def update_user_role(user_id):
    data = request.get_json()
    new_role = data.get('role')

    if new_role not in ['admin', 'student']:
        return jsonify({'error': 'Invalid role. Must be admin or student'}), 400

    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'User not found'}), 404

    user.role = new_role
    db.session.commit()
    return jsonify({'message': f'User role updated to {new_role}', 'user': {'id': user.id, 'username': user.username, 'role': user.role}})
