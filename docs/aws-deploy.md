# AWS deploy (learn-by-SmartScan)

You do **not** need AWS credentials to finish the app. This file is the map from Azure habits to AWS, plus the exact knobs to turn **once you have an account and a URL**.

SmartScan is three containers: **frontend** (nginx), **backend** (FastAPI + OCR + MiniLM), **qdrant**. Production compose already keeps Qdrant off the public internet and serves `/api` from the same origin as the UI.

## Azure name → AWS name

| You know this (Azure) | Use this (AWS) | SmartScan use |
|---|---|---|
| Resource group + region | Account + **Region** (pick one, e.g. `ap-south-1`) | All resources in that region |
| Resource group | Tags + optional **VPC** | One VPC for the app |
| Azure Container Registry (ACR) | **ECR** | Store `smartscan-backend` and `smartscan-frontend` images |
| Container Apps / App Service / AKS | **ECS Fargate** (managed containers) or **EC2** + Docker | Run the three services |
| VNet | **VPC** (public + private subnets) | ALB public, Qdrant private |
| NSG | **Security group** | 443 in on ALB; no 6333 from internet |
| App Gateway / Front Door | **ALB** + **ACM** certificate | HTTPS URL |
| Key Vault | **Secrets Manager** or SSM Parameter Store | `GROQ_API_KEY`, LangSmith |
| Azure Monitor | **CloudWatch** logs | ECS/EC2 container logs |
| Managed disk / files | **EFS** (shared) or EBS | Qdrant `/qdrant/storage` |
| “Just give me a VM” | **EC2** | Fastest first deploy |

Do **not** put this backend on **Lambda**. Tesseract + PyTorch + MiniLM need a real container and RAM.

## Two learning paths (when you have credentials)

### Path A — one EC2 box (this is the $100 path)

Same as running `docker compose -f docker-compose.yml up` on a Linux VM. Do this before ECS.

Spend shape in `ap-south-1`, on-demand, leaving the instance running all month:

| Choice | Rough cost | Why |
|---|---|---|
| **t3.medium** (2 vCPU, 4 GB) + 30 GB gp3 | about $30/month | Fits MiniLM, Tesseract, and Qdrant |
| Stopped instance | a few dollars for the disk | Compute stops; the $100 credit lasts longer |
| NAT Gateway, ALB, or EFS | dollars per day | Skip these on the first deploy |

A t3.small (2 GB) is likely to be killed while the embedding model loads. Open the security group to **22 from your IP** and **80 from the internet**. Do not open **8000** or **6333**. Production compose does not publish them.

1. Ubuntu 24.04, t3.medium, 30 GB, region `ap-south-1`.
2. Install Docker Engine and the Compose plugin.
3. Clone the repo. Copy `backend/.env.example` to `backend/.env`.
4. Put `GROQ_API_KEY` in that file. Also set `SMARTSCAN_API_KEY` and `SMARTSCAN_TOKEN_SECRET` to long random values before the address is public. Never commit that file.
5. In the repo directory, set `PUBLIC_APP_URL` to the EC2 public DNS with `http://` and no trailing slash. Let's Encrypt will not issue a certificate for `*.amazonaws.com`. HTTPS waits until you have your own domain.
6. `docker compose -f docker-compose.yml up -d --build`
7. Open `http://YOUR_DNS/health`, then the same host in a browser, create an account, and upload PDFs again. Old chunks have no owner.

The UI listens on host port 80. nginx on that port proxies `/api` and `/health`. Accounts already separate documents. The API key is the extra gate for a public address. Stopping the instance in the EC2 console stops the compute charge. Leave the $10 budget alarm on.

### Path B — ECS Fargate (closer to Azure Container Apps)

1. **ECR**: create repos, `docker build` / `push` backend and frontend.
2. **Secrets Manager**: Groq + LangSmith keys.
3. **ECS cluster** + three services on one Cloud Map namespace. The frontend nginx file proxies to hostname **`backend`** — name the backend service `backend` (or change `frontend/nginx.conf`).
4. **ALB**: HTTPS listener (ACM cert) → frontend service port 80. Idle timeout ≥ 120s (SSE). Health check `/health` (proxied) or frontend `/`.
5. Qdrant task: **no public IP**, EFS volume on `/qdrant/storage`.
6. Set `PUBLIC_APP_URL=https://your-alb-or-domain` on the backend task.

Placeholder task definitions live in [`infra/aws/`](../infra/aws/). Replace `ACCOUNT`, `REGION`, and image URIs when you have them.

## The only URL-related settings

When AWS gives you a hostname (ALB DNS or Route 53):

| Variable | Where | Value |
|---|---|---|
| `PUBLIC_APP_URL` | Backend env | `https://smartscan.yourdomain.com` (no trailing slash) |
| `ALLOWED_ORIGINS` | Backend env | Optional extra origins; `PUBLIC_APP_URL` is already allowed |
| `VITE_API_URL` | Frontend **image build** | Leave **empty** so `/api` is same origin |
| `QDRANT_URL` | Backend env | `http://qdrant:6333` on the private network |

You do not bake Groq or AWS keys into the frontend.

## What is already “prod-shaped” in this repo

- Health: `GET /health`
- nginx `/api` proxy, SSE unbuffered, 12MB uploads
- Qdrant and the API are not published on the host in `docker-compose.yml` (nginx is the only public port)
- Accounts, per-user document filters, and an optional `SMARTSCAN_API_KEY`
- MiniLM baked into the backend image (first **container** start still loads weights into RAM)
- Secrets via env files locally; on AWS use Secrets Manager instead of committing `.env`

Still **your** job when you want the instance: launch the EC2 box, put secrets in `backend/.env` on that machine, and stop the instance when you are done. This repo does not create AWS resources.

Accounts are already in the app. Cognito is not required for the first public URL. Path B (ECS, ALB, NAT, EFS) is the later practice, and it spends the credit much faster.

## Suggested order

1. Keep the billing alarm. One region: `ap-south-1`.
2. Path A until `http://YOUR_DNS/health` and a signed-in chat work.
3. Add a domain and HTTPS before real receipts stay on the server. A public `http://` URL can be read on the network.
4. Move secrets off the VM into Secrets Manager when you outgrow the `.env` file.
5. Repeat on ECS using the JSON under `infra/aws/` only after Path A is boring.
