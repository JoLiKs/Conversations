module.exports = {
  apps: [{
    name: 'conversation',
    cwd: '/root/Conversation',
    script: '.venv/bin/gunicorn',
    interpreter: 'none',
    args: '-b 127.0.0.1:8020 --timeout 180 --workers 1 --threads 4 app:app'
  }]
};
