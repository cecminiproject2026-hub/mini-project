import hashlib
import smtplib
from email.message import EmailMessage
from urllib.parse import quote


def normalize_email(value):
    return value.strip().casefold() if isinstance(value, str) else ''


def token_digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def send_project_invite(config, email, project_title, inviter_name, role, invite_token):
    required = ('SMTP_HOST', 'SMTP_FROM')
    if any(not config.get(key) for key in required):
        raise RuntimeError('SMTP_HOST and SMTP_FROM must be configured to send invitations.')

    invite_url = (
        f"{config['FRONTEND_URL'].rstrip('/')}/?invite_token={quote(invite_token)}"
    )
    message = EmailMessage()
    message['Subject'] = f'Invitation to collaborate on {project_title}'
    message['From'] = config['SMTP_FROM']
    message['To'] = email
    message.set_content(
        f'{inviter_name} invited you to collaborate on "{project_title}" as a {role}.\n\n'
        f'Accept the invitation by signing in with the invited email address:\n{invite_url}\n\n'
        'This invitation expires in seven days. If you were not expecting it, ignore this email.'
    )

    smtp_class = smtplib.SMTP_SSL if config.get('SMTP_USE_SSL', False) else smtplib.SMTP
    with smtp_class(config['SMTP_HOST'], config['SMTP_PORT'], timeout=15) as smtp:
        if config.get('SMTP_USE_STARTTLS', True) and not config.get('SMTP_USE_SSL', False):
            smtp.starttls()
        if config.get('SMTP_USERNAME'):
            smtp.login(config['SMTP_USERNAME'], config.get('SMTP_PASSWORD', ''))
        smtp.send_message(message)
