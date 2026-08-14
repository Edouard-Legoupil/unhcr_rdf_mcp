# Azure Function App Deployment Guide for UNHCR MCP Server

This guide provides step-by-step instructions for deploying the UNHCR MCP Server as an Azure Function App.

## Prerequisites

- [Azure Account](https://azure.microsoft.com/) with active subscription
- [Azure CLI](https://docs.microsoft.com/en-us/cli/azure/install-azure-cli) installed
- [Azure Functions Core Tools](https://docs.microsoft.com/en-us/azure/azure-functions/functions-run-local?tabs=v4%2Cwindows%2Cnodejs%2Cportal%2Cbash) installed
- [Docker](https://docs.docker.com/get-docker/) (for container deployment)
- [Python 3.10+](https://www.python.org/downloads/) (for local development)

## Deployment Options

There are two main ways to deploy to Azure Functions:

1. **Direct Deployment** - Deploy Python code directly to Azure Functions
2. **Container Deployment** - Deploy as a Docker container

## Important Notes for Copilot Studio Integration

**Copilot Studio requires Streamable HTTP transport**, which this implementation fully supports. The MCP endpoint is exposed at `/api/mcp` (Azure Functions v4 automatically adds the `/api` prefix).

When configuring Copilot Studio:
- **MCP Server URL**: `https://<your-function-app>.azurewebsites.net/api/mcp`
- **Transport**: Streamable HTTP (not SSE)
- **Authentication**: Anonymous (or configure as needed)

The following endpoints are available:
- `GET /api/health` - Health check
- `GET /api/info` - Server information and tool listing
- `GET /api/openapi.json` - OpenAPI 3.0 schema for tool discovery
- `GET /.well-known/mcp/schema` - **MCP schema discovery** (CRITICAL for Copilot Studio)
- `GET /.well-known/mcp` - MCP protocol schema
- `GET /.well-known/openapi.json` - Redirects to OpenAPI schema
- `POST /api/mcp` - MCP protocol endpoint (Streamable HTTP)

For testing purposes, you can use:
```bash
# Test health endpoint
curl https://<function-app>.azurewebsites.net/api/health

# List available tools via MCP endpoint
curl -X POST https://<function-app>.azurewebsites.net/api/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}'
```

## Option 1: Direct Deployment

### Step 1: Create Azure Resources

```bash
# Login to Azure
az login

# Set your subscription
az account set --subscription "Your-Subscription-Name"

# Create a resource group
az group create --name unhcr-mcp-rg --location swedencentral

# Create a Storage Account (required for Azure Functions)
az storage account create --name unhcrmcpstorage --location eastus  --resource-group mcp --sku Standard_LRS

# Create the Function App
az functionapp create \
  --resource-group mcp \
  --consumption-plan-location eastus \
  --runtime python \
  --runtime-version 3.11 \
  --functions-version 4 \
  --name unhcr-rdf-mcp-function \
  --storage-account unhcrmcpstorage \
  --os-type Linux
```

### Step 2: Configure Function App

**⚠️ CRITICAL: You MUST set FUNCTIONS_WORKER_RUNTIME to "python" or Azure will run in .NET mode (Kestrel) and your Python functions won't load!**

```bash
# Set the runtime to Python (CRITICAL - without this, functions won't load!)
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings FUNCTIONS_WORKER_RUNTIME="python"

# Set Functions extension version
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings FUNCTIONS_EXTENSION_VERSION="~4"

# Set Python path to include src directory
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings PYTHONPATH="./src"

# Set environment variables for UNHCR API
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings UNHCR_API_BASE_URL="https://api-data-dev.unhcr.org"

az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings ENVIRONMENT="production"

az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
  --resource-group mcp \
  --settings LOG_LEVEL="INFO"
```

### Step 3: Deploy the Function App

```bash
# Build locally using the correct requirements file
func azure functionapp publish unhcr-rdf-mcp-function \
  --build local \
  --python \
  --requirements requirements-azure.txt  
```

### Step 4: Test the Deployment

```bash
# Get the function app URL
az functionapp show --name unhcr-rdf-mcp-function  --resource-group mcp --query defaultHostName -o tsv

# Test the health endpoint
curl https://unhcr-mcp-function.azurewebsites.net/api/health

# Test the MCP endpoint
curl -X POST https://unhcr-mcp-function.azurewebsites.net/api/mcp \
  -H "Content-Type: application/json" \
  -d '{"method": "tools/list"}'
```

## Option 2: Container Deployment

### Step 1: Build the Docker Image

```bash
# Build the Azure Functions Docker image
docker build -t unhcr-mcp-azure -f Dockerfile.azure .

# Test locally
docker run -p 8080:80 unhcr-mcp-azure

# Test the local container
curl http://localhost:8080/api/health
```

### Step 2: Push to Azure Container Registry

```bash
# Create Azure Container Registry
az acr create  --resource-group mcp --name unhcrmcpacr --sku Basic

# Login to ACR
az acr login --name unhcrmcpacr

# Tag and push the image
docker tag unhcr-mcp-azure unhcrmcpacr.azurecr.io/unhcr-mcp-azure:v1

docker push unhcrmcpacr.azurecr.io/unhcr-mcp-azure:v1
```

### Step 3: Create Function App with Container

```bash
# Create a Premium Function App (required for containers)
az functionapp create \
   --resource-group mcp \
  --name unhcr-mcp-container \
  --storage-account unhcrmcpstorage \
  --runtime custom \
  --functions-version 4 \
  --docker-image unhcrmcpacr.azurecr.io/unhcr-mcp-azure:v1 \
  --docker-registry-server-url unhcrmcpacr.azurecr.io \
  --docker-registry-server-user <ACR-username> \
  --docker-registry-server-password <ACR-password>
```

### Step 4: Configure Container Function App

```bash
# Set environment variables
az functionapp config appsettings set \
  --name unhcr-mcp-container \
   --resource-group mcp \
  --settings UNHCR_API_BASE_URL="https://api-data-dev.unhcr.org"

az functionapp config appsettings set \
  --name unhcr-mcp-container \
   --resource-group mcp \
  --settings ENVIRONMENT="production"
```

## Configuration Reference

### Required Environment Variables

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `UNHCR_API_BASE_URL` | Base URL for UNHCR API | `https://api-data-dev.unhcr.org` | No |
| `UNHCR_API_VERSION` | API version | `v0` | No |
| `ENVIRONMENT` | Environment name | `development` | No |
| `LOG_LEVEL` | Logging level | `INFO` | No |
| `LOG_FORMAT` | Logging format | `json` | No |

### Optional Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `API_TIMEOUT` | Request timeout in seconds | `30` |
| `API_MAX_RETRIES` | Maximum retry attempts | `3` |
| `RATE_LIMIT_REQUESTS` | Requests per period | `100` |
| `RATE_LIMIT_PERIOD` | Rate limit period in seconds | `60` |
| `CACHE_ENABLED` | Enable caching | `true` |
| `CACHE_TTL` | Cache TTL in seconds | `300` |
| `HTTP_POOL_SIZE` | HTTP connection pool size | `10` |
| `HTTP_MAX_CONNECTIONS` | Maximum HTTP connections | `100` |

## Azure-Specific Configuration

### Application Insights Integration

```bash
# Enable Application Insights
az monitor app-insights create --name unhcr-mcp-insights  --resource-group mcp --location eastus

# Link to Function App
az functionapp update \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --app-insights unhcr-mcp-insights
```

### Auto-scaling Configuration

```bash
# Update consumption plan for better scaling
az functionapp update \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --max-concurrent-requests 200 \
  --max-concurrent-instances 20
```

### Key Vault Integration (for API keys)

```bash
# Create Key Vault
az keyvault create --name unhcr-mcp-kv  --resource-group mcp --location eastus

# Store API key in Key Vault
az keyvault secret set --vault-name unhcr-mcp-kv --name UNHCR-API-KEY --value "your-api-key"

# Grant Function App access to Key Vault
az keyvault set-policy --name unhcr-mcp-kv --object-id <function-app-identity> --secret-permissions get

# Configure Function App to use Key Vault
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --settings KEYVAULT_URL="https://unhcr-mcp-kv.vault.azure.net/"
```

## Monitoring and Logging

### View Logs

```bash
# Stream logs from Function App
az webapp log tail --name unhcr-rdf-mcp-function  --resource-group mcp

# Download logs
az webapp log download --name unhcr-rdf-mcp-function  --resource-group mcp
```

### Application Insights Queries

```kusto
// Get request count by endpoint
requests
| where cloud_RoleName == "unhcr-mcp-function"
| summarize count() by name
| order by count_ desc

// Get error rates
requests
| where cloud_RoleName == "unhcr-mcp-function"
| where success == false
| summarize count() by name, resultCode
| order by count_ desc

// Get response times
requests
| where cloud_RoleName == "unhcr-mcp-function"
| summarize avg(duration) by name
| order by avg_duration desc
```

## CI/CD Pipeline

### GitHub Actions Workflow

Create `.github/workflows/azure-deploy.yml`:

```yaml
name: Deploy to Azure Functions

on:
  push:
    branches: [ main ]
  pull_request:
    branches: [ main ]

env:
  AZURE_FUNCTIONAPP_NAME: unhcr-rdf-mcp-function
  AZURE_RESOURCE_GROUP: unhcr-mcp-rg

jobs:
  build-and-deploy:
    runs-on: ubuntu-latest
    steps:
    - uses: actions/checkout@v3
    
    - name: Set up Python
      uses: actions/setup-python@v4
      with:
        python-version: '3.11'
    
    - name: Install dependencies
      run: |
        python -m pip install --upgrade pip
        pip install -r requirements-azure.txt
    
    - name: Run tests
      run: |
        python -m pytest tests/ -v
    
    - name: 'Login via Azure CLI'
      uses: azure/login@v1
      with:
        creds: ${{ secrets.AZURE_CREDENTIALS }}
    
    - name: 'Deploy to Azure Functions'
      uses: Azure/functions-action@v1
      with:
        app-name: ${{ env.AZURE_FUNCTIONAPP_NAME }}
        resource-group: ${{ env.AZURE_RESOURCE_GROUP }}
        publish-profile: ${{ secrets.AZURE_FUNCTIONAPP_PUBLISH_PROFILE }}
        python-version: '3.11'
```

### Azure DevOps Pipeline

```yaml
trigger:
- main

variables:
  azureSubscription: 'Your-Azure-Service-Connection'
  functionAppName: 'unhcr-mcp-function'
  resourceGroup: 'unhcr-mcp-rg'

stages:
- stage: Build
  jobs:
  - job: BuildAndTest
    pool:
      vmImage: 'ubuntu-latest'
    steps:
    - task: UsePythonVersion@0
      inputs:
        versionSpec: '3.11'
    
    - script: |
        python -m pip install --upgrade pip
        pip install -r requirements-azure.txt
      displayName: 'Install dependencies'
    
    - script: |
        python -m pytest tests/ -v
      displayName: 'Run tests'

- stage: Deploy
  dependsOn: Build
  jobs:
  - job: Deploy
    pool:
      vmImage: 'ubuntu-latest'
    steps:
    - task: AzureFunctionApp@1
      inputs:
        azureSubscription: $(azureSubscription)
        appType: 'functionAppLinux'
        appName: $(functionAppName)
        resourceGroup: $(resourceGroup)
        package: '.'
        runtime: 'python'
        runtimeVersion: '3.11'
        functionsVersion: '4'
        startUpCommand: 'python -m azure_functions_worker'
```

## Troubleshooting

### Common Issues

1. **Import Errors**
   - Ensure `PYTHONPATH` is set to `./src`
   - Check that all dependencies are in `requirements-azure.txt`

2. **Cold Start Issues**
   - Consider using Premium Plan for better cold start performance
   - Set `WEBSITE_MAX_DYNAMIC_APPLICATION_SCALE_OUT` to limit scaling

3. **Timeout Issues**
   - Increase `functionTimeout` in host.json
   - Set `FUNCTIONS_EXTENSION_VERSION` to `~4`

4. **Connection Issues**
   - Check that UNHCR API is accessible from Azure
   - Test with `curl` from Azure Cloud Shell

### Debugging Tips

```bash
# Enable detailed logging
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --settings LOG_LEVEL="DEBUG"

# Check function app logs
az webapp log tail --name unhcr-rdf-mcp-function  --resource-group mcp

# Test locally with Azure Functions Core Tools
func start
```

### Copilot Studio Connection Issues

If Copilot Studio cannot connect to your MCP server:

0. **⚠️ FIRST: Check if Python runtime is loaded**
   - Run: `curl -i https://<function-app>.azurewebsites.net/api/health`
   - If you see `server: Kestrel` in the response headers, **Python runtime is NOT loaded**
   - **FIX**: Set `FUNCTIONS_WORKER_RUNTIME=python` in Application Settings
   
0.5. **⚠️ CRITICAL: Verify MCP Schema Discovery Endpoints**
   - **PRIMARY**: Test MCP schema discovery endpoint:
     ```bash
     curl -i -X GET https://<function-app>.azurewebsites.net/.well-known/mcp/schema
     ```
     - **EXPECTED**: HTTP 200 with JSON containing "capabilities", "tools", "serverInfo"
     - **IF FAILS (404)**: MCP schema endpoint not implemented
     - **FIX**: Ensure `mcp_schema_handler` is implemented in `src/unhcr_rdf_mcp/azure/host.py`
   
   - **SECONDARY**: Test MCP protocol schema:
     ```bash
     curl -i -X GET https://<function-app>.azurewebsites.net/.well-known/mcp
     ```
     - **EXPECTED**: HTTP 200 with JSON-RPC 2.0 schema
     - **IF FAILS (404)**: MCP protocol schema endpoint not implemented
     - **FIX**: Ensure `mcp_protocol_handler` is implemented in `src/unhcr_rdf_mcp/azure/host.py`

0.6. **⚠️ CRITICAL: Verify Streamable HTTP transport configuration**
   - Run: `curl -i -X POST https://<function-app>.azurewebsites.net/api/mcp \
     -H "Content-Type: application/json" \
     -d '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "1.0"}}}'`
   - **EXPECTED**: Should return 200 with `Mcp-Session-Id` header
   - **IF FAILS**: Check that `stateless_http=True` and `json_response=True` are set in `mcp_app.http_app()` call
   - **FIX**: Ensure these parameters are present in `src/unhcr_rdf_mcp/azure/host.py`
   
1. **Verify the endpoint URL**
   - The URL must be: `https://<function-app>.azurewebsites.net/api/mcp`
   - NOT `/mcp` alone - Azure Functions v4 adds `/api` prefix automatically

2. **Test the endpoint manually**
   ```bash
   # First, test health
   curl https://<function-app>.azurewebsites.net/api/health
   
   # Then test MCP discovery (GET should return 405, POST should work)
   curl -X POST https://<function-app>.azurewebsites.net/api/mcp \
     -H "Content-Type: application/json" \
     -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}'
   ```

3. **Check CORS settings**
   - Ensure CORS is configured to allow Copilot Studio and other AI platform domains
   - Add CORS allowed origins in Azure Portal or via CLI:
   ```bash
   # Add all required domains for Copilot Studio and other AI platforms
   az functionapp cors add \
     --name <function-app> \
     --resource-group <resource-group> \
     --allowed-origins "https://copilotstudio.microsoft.com https://*.copilotstudio.microsoft.com https://copilot.microsoft.com https://*.copilot.microsoft.com https://m365.cloud.microsoft https://*.m365.cloud.microsoft https://claude.ai https://*.claude.ai"
   
   # Or set via application settings (alternative approach)
   az functionapp config appsettings set \
     --name <function-app> \
     --resource-group <resource-group> \
     --settings "CORS_ALLOWED_ORIGINS=https://copilotstudio.microsoft.com,https://*.copilotstudio.microsoft.com,https://copilot.microsoft.com,https://*.copilot.microsoft.com,https://m365.cloud.microsoft,https://*.m365.cloud.microsoft,https://claude.ai,https://*.claude.ai"
   ```

4. **Verify Streamable HTTP transport**
   - The server must respond to POST requests with proper MCP protocol
   - GET requests to /mcp will return 405 (Method Not Allowed) - this is expected

5. **Check for 404 errors**
   - If you get 404 on `/mcp`, try `/api/mcp` instead
   - Azure Functions v4 automatically prefixes HTTP functions with `/api`

6. **Verify function is loaded**
   - Check Azure Function App logs for startup errors
   - Ensure the `function_app` module loads successfully
   - Verify Python dependencies are installed (especially `azure-functions` and `fastmcp`)

## Security Considerations

### Authentication

```bash
# Enable authentication for the Function App
az functionapp auth enable \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --action LoginWithAzureActiveDirectory

# Configure allowed token audiences
az functionapp auth update \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --allowed-audiences "https://unhcr-mcp-function.azurewebsites.net"
```

### Network Security

```bash
# Restrict access to specific IPs
az functionapp config access-restriction add \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --rule-name "Allow-Office-IP" \
  --action Allow \
  --ip-address "123.45.67.89/32" \
  --priority 100

# Block all other traffic
az functionapp config access-restriction add \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --rule-name "Deny-All" \
  --action Deny \
  --ip-address "0.0.0.0/0" \
  --priority 200
```

## Performance Optimization

### Caching Configuration

```bash
# Enable Azure Redis Cache
az redis create --name unhcr-mcp-redis  --resource-group mcp --location eastus --sku Basic --vm-size C0

# Configure Function App to use Redis
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --settings REDIS_HOST="unhcr-mcp-redis.redis.cache.windows.net"
```

### Scale Configuration

```bash
# Update scale settings for Premium Plan
az functionapp update \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --min-instances 1 \
  --max-instances 10
```

## Cost Optimization

### Consumption Plan Settings

```bash
# Set memory limit
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --settings FUNCTIONS_WORKER_PROCESS_COUNT="1"

# Set timeout (max 10 minutes for Consumption Plan)
az functionapp config appsettings set \
  --name unhcr-rdf-mcp-function \
   --resource-group mcp \
  --settings FUNCTIONS_TIMEOUT="00:10:00"
```

## API Management Integration

### Create API Management Instance

```bash
# Create API Management
az apim create --name unhcr-mcp-apim  --resource-group mcp --location eastus --publisher-name "UNHCR" --publisher-email "admin@unhcr.org" --sku-name Developer

# Import Function App as API
az apim api import \
  --name unhcr-mcp-api \
   --resource-group mcp \
  --service-name unhcr-mcp-apim \
  --specification-url "https://unhcr-mcp-function.azurewebsites.net/api/swagger.json" \
  --specification-format OpenApiJson \
  --backend-url "https://unhcr-mcp-function.azurewebsites.net/api"
```

## Monitoring Dashboard

Create a custom dashboard in Azure Portal with:

1. **Request Count** - Total requests to the Function App
2. **Response Time** - Average response time
3. **Error Rate** - Percentage of failed requests
4. **Throughput** - Requests per second
5. **Memory Usage** - Memory consumption
6. **Execution Time** - Function execution duration

## Support

For issues with Azure deployment:
- Check [Azure Functions Documentation](https://docs.microsoft.com/en-us/azure/azure-functions/)
- Use [Azure Functions Troubleshooting Guide](https://docs.microsoft.com/en-us/azure/azure-functions/functions-troubleshoot)
- Contact Azure Support for platform-specific issues

## Resources

- [Azure Functions Python Documentation](https://docs.microsoft.com/en-us/azure/azure-functions/functions-reference-python)
- [Azure Functions HTTP Bindings](https://docs.microsoft.com/en-us/azure/azure-functions/functions-bindings-http-webhook)
- [Azure Functions Deployment](https://docs.microsoft.com/en-us/azure/azure-functions/deployment-zip-push)
- [Azure Functions Best Practices](https://docs.microsoft.com/en-us/azure/azure-functions/functions-best-practices)
