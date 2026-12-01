#!/bin/bash
# Open an encrypted tunnel to the deployed UI. Usage: deploy/tunnel.sh [local-port]
set -euo pipefail
: "${AWS_PROFILE:?Set AWS_PROFILE to the AWS CLI profile that owns the swarm-lab stack}"; export AWS_PROFILE
PORT="${1:-8501}"
HOST=$(aws cloudformation describe-stacks --stack-name swarm-lab \
  --query 'Stacks[0].Outputs[?OutputKey==`PublicIp`].OutputValue' --output text)
echo "Swarm Lab: http://localhost:$PORT  (Ctrl-C to close)"
exec ssh -i "${SWARM_LAB_SSH_KEY:-$HOME/.ssh/swarm-lab}" -N -o ExitOnForwardFailure=yes \
  -L "$PORT:localhost:8501" "ec2-user@$HOST"
