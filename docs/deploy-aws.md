# AWS deployment

Optional. The UI runs on one EC2 instance (`t3.small`), defined in [`deploy/swarm-lab.yaml`](../deploy/swarm-lab.yaml) as the CloudFormation stack `swarm-lab`. The UI port is not open to the internet: you reach it through an SSH tunnel, and only the address in the `AllowedCidr` parameter can SSH in. Results live on the instance at `/opt/swarm-lab/data/results.db`.

## First deploy

```bash
export AWS_PROFILE=your-profile
ssh-keygen -t ed25519 -f ~/.ssh/swarm-lab -N ""
aws cloudformation deploy --stack-name swarm-lab --template-file deploy/swarm-lab.yaml \
    --parameter-overrides AllowedCidr=<your-ip>/32 SshPublicKey="$(cat ~/.ssh/swarm-lab.pub)" \
    VpcId=<vpc-id> SubnetId=<public-subnet-id>
deploy/push.sh        # copy the current code to the instance and start the UI
```

## Day to day

```bash
export AWS_PROFILE=your-profile
deploy/tunnel.sh      # then open http://localhost:8501 (Ctrl-C closes the tunnel)
deploy/push.sh        # redeploy the current code and restart the UI
```

Set `SWARM_LAB_SSH_KEY` if your key is not at `~/.ssh/swarm-lab`.

- **Questions**: `push.sh` never overwrites the instance's `questions/questions_v3.jsonl`, so edits made in the deployed UI survive a redeploy.
- **API keys**: put `ANTHROPIC_API_KEY=...` and `OPENAI_API_KEY=...` lines in `/etc/swarm-lab.env` on the instance (owner root, mode 600), then `sudo systemctl restart swarm-lab`.
- **Your IP changed**: rerun the `aws cloudformation deploy` command with `--parameter-overrides AllowedCidr=<new-ip>/32` (other parameters keep their values).
- **Tear down**: `aws cloudformation delete-stack --stack-name swarm-lab`. This deletes the instance and its results.
