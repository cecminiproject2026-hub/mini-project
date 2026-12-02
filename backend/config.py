import os
from dotenv import load_dotenv
load_dotenv()
class Config:
 SECRET_KEY=os.getenv('SECRET_KEY','dev-only-change-me')
 CORS_ORIGINS=os.getenv('CORS_ORIGINS','http://localhost:5173')
 OIDC_DISCOVERY_URL=os.getenv('OIDC_DISCOVERY_URL','')
 OIDC_CLIENT_ID=os.getenv('OIDC_CLIENT_ID','')
 OIDC_CLIENT_SECRET=os.getenv('OIDC_CLIENT_SECRET','')
 OIDC_REDIRECT_URI=os.getenv('OIDC_REDIRECT_URI','')
 FRONTEND_URL=os.getenv('FRONTEND_URL','http://localhost:5173')
 SMTP_HOST=os.getenv('SMTP_HOST','')
 SMTP_PORT=int(os.getenv('SMTP_PORT','587'))
 SMTP_USERNAME=os.getenv('SMTP_USERNAME','')
 SMTP_PASSWORD=os.getenv('SMTP_PASSWORD','')
 SMTP_FROM=os.getenv('SMTP_FROM','')
 SMTP_USE_STARTTLS=os.getenv('SMTP_USE_STARTTLS','true').lower() == 'true'
 SMTP_USE_SSL=os.getenv('SMTP_USE_SSL','false').lower() == 'true'
 SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE','true').lower() == 'true'
 MODEL_NAME=os.getenv('MODEL_NAME','sentence-transformers/all-MiniLM-L6-v2')
 PATENT_PROVIDER_NAME=os.getenv('PATENT_PROVIDER_NAME','Configured patent provider')
 PATENT_PROVIDER_URL=os.getenv('PATENT_PROVIDER_URL','')
 PATENT_PROVIDER_API_KEY=os.getenv('PATENT_PROVIDER_API_KEY','')
 GITHUB_TOKEN=os.getenv('GITHUB_TOKEN','')
 HARDWARE_ESTIMATOR_CONFIG=os.getenv(
  'HARDWARE_ESTIMATOR_CONFIG',
  os.path.join(os.path.dirname(__file__),'data','hardware_estimator_reference.json'),
 )
 ALERT_DEFAULT_SEARCH_PERIOD_HOURS=int(os.getenv('ALERT_DEFAULT_SEARCH_PERIOD_HOURS','24'))
 ALERT_WORKER_POLL_SECONDS=int(os.getenv('ALERT_WORKER_POLL_SECONDS','60'))
 MYSQL={k:os.getenv('MYSQL_'+k,v) for k,v in [('HOST','localhost'),('PORT','3306'),('USER','root'),('PASSWORD',''),('DATABASE','student_research')]}
