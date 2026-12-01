#!/bin/bash
# Copy the current app to the instance and restart it. Usage: deploy/push.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_PROFILE:?Set AWS_PROFILE to the AWS CLI profile that owns the swarm-lab stack}"; export AWS_PROFILE
KEY="${SWARM_LAB_SSH_KEY:-$HOME/.ssh/swarm-lab}"
HOST=$(aws cloudformation describe-stacks --stack-name swarm-lab \
  --query 'Stacks[0].Outputs[?OutputKey==`PublicIp`].OutputValue' --output text)
SSH_OPTS=(-i "$KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)

tar -czf /tmp/swarm-lab-app.tgz --exclude __pycache__ app.py swarm_lab questions/questions_v3.jsonl requirements.txt .streamlit
scp "${SSH_OPTS[@]}" /tmp/swarm-lab-app.tgz "ec2-user@$HOST:/tmp/app.tgz"
ssh "${SSH_OPTS[@]}" "ec2-user@$HOST" 'sudo bash -s' <<'REMOTE'
set -euo pipefail
cloud-init status --wait >/dev/null
rm -rf /tmp/bundle && mkdir /tmp/bundle && tar -xzf /tmp/app.tgz -C /tmp/bundle
cd /opt/swarm-lab
rm -rf app/swarm_lab app/swarm_lab.py
cp -r /tmp/bundle/app.py /tmp/bundle/swarm_lab /tmp/bundle/requirements.txt /tmp/bundle/.streamlit app/
# Keep questions edited in the UI across redeploys.
mkdir -p app/questions
# Carry over a question set edited under the old flat layout.
[ -f app/questions_v3.jsonl ] && mv -n app/questions_v3.jsonl app/questions/
cp -n /tmp/bundle/questions/questions_v3.jsonl app/questions/
chown -R swarm:swarm app
[ -d .venv ] || sudo -u swarm python3.12 -m venv .venv
sudo -u swarm .venv/bin/pip install -q -r app/requirements.txt
systemctl restart swarm-lab
sleep 5
systemctl is-active swarm-lab
REMOTE
echo "Deployed. Open it with deploy/tunnel.sh"
