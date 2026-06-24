from website import create_app, db
from website.models import User, Equipment
from werkzeug.security import generate_password_hash

app = create_app()
with app.app_context():
    db.create_all()

    if not User.query.filter_by(username='admin').first():
        admin = User(
            username='admin',
            email='admin@lab.edu',
            password_hash=generate_password_hash('admin'),
            role='admin'
        )
        db.session.add(admin)

    equip_list = [
        Equipment(name='Oscilloscope - Tektronix', category='Measurement', service_rate=2.0),
        Equipment(name='Function Generator', category='Signal', service_rate=3.0),
        Equipment(name='Digital Multimeter', category='Measurement', service_rate=4.0),
        Equipment(name='Soldering Station', category='Assembly', service_rate=1.5),
        Equipment(name='Logic Analyzer', category='Digital', service_rate=2.5),
        Equipment(name='Power Supply Unit', category='Power', service_rate=5.0),
        Equipment(name='Spectrum Analyzer', category='RF', service_rate=1.0),
        Equipment(name='PCB Drilling Machine', category='Fabrication', service_rate=0.8),
    ]

    for eq in equip_list:
        if not Equipment.query.filter_by(name=eq.name).first():
            db.session.add(eq)

    db.session.commit()
    print('Seed data inserted successfully!')
    print('Admin login: admin / admin')
