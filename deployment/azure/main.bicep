// SP Traveler Tracker on Azure (US). Deploy into an existing resource group:
//   az deployment group create -g rg-sptracker -f deployment/azure/main.bicep -p @deployment/azure/main.parameters.json
// Creates: managed identity, Log Analytics, Container Apps environment (web, api, worker, mcp), ACR,
// Azure SQL (Entra-only auth, the app identity is the admin), Blob storage for credential documents,
// Azure Cache for Redis (Celery broker), Communication Services email, Key Vault for secrets.
// Uses an EXISTING Azure OpenAI resource with a GPT-5 deployment (and optional Content Safety).

targetScope = 'resourceGroup'

@description('US region for all resources.')
@allowed(['eastus', 'eastus2', 'centralus', 'southcentralus', 'westus2', 'westus3', 'northcentralus'])
param location string = 'eastus2'

@description('Short name used as a prefix, lowercase letters and digits.')
@minLength(3)
@maxLength(12)
param prefix string = 'sptracker'

@description('Image tag pushed to the registry (see deployment/README.md).')
param imageTag string = 'latest'

@description('Microsoft Entra tenant used for sign-in.')
param entraTenantId string = tenant().tenantId

@description('Client ID of the "SP Tracker" app registration (platform: Web). The API signs people in with it.')
param entraClientId string

@description('Client secret of that app registration. Stored in Key Vault; the browser never sees it.')
@secure()
param entraClientSecret string

@description('Signs the session cookie. Pass a fixed random value (32+ characters) to keep people signed in across deployments; the default is new on every deployment, which signs everyone out.')
@secure()
param jwtSecret string = '${newGuid()}${newGuid()}'

@description('Existing Azure OpenAI endpoint and GPT-5 deployment name.')
param openAiEndpoint string
param openAiDeployment string = 'gpt-5'
@description('Name of the Azure OpenAI resource if it is in THIS resource group (grants the app identity access). Leave empty to grant access yourself.')
param openAiResourceName string = ''

@description('Optional Azure AI Content Safety endpoint for Prompt Shields.')
param contentSafetyEndpoint string = ''

@description('First admin user (work email); they sign in with Microsoft.')
param seedAdminEmail string

@description('MCP keys as "key:user@email" pairs, comma separated. Leave empty to disable MCP access.')
@secure()
param mcpApiKeys string = ''

@description('Keep both false until you are ready to send the combined report email.')
param notifierEnabled bool = false
param notifierAutoSend bool = false

@description('Master switch for ALL outgoing e-mail. false = e-mails are saved in the app but never sent.')
param emailEnabled bool = false

@description('acs = Azure Communication Services (created by this template); graph = a Microsoft 365 mailbox through Microsoft Graph.')
@allowed(['acs', 'graph'])
param emailProvider string = 'acs'

@description('graph only: the mailbox that sends, e.g. sp-tracker@company.com (a shared mailbox is fine).')
param emailSenderAddress string = ''

@description('graph only: tenant of the mailbox. Defaults to the tenant you deploy into.')
param graphTenantId string = tenant().tenantId

@description('graph only: client ID of the app registration that has the Mail.Send application permission.')
param graphClientId string = ''

@description('graph only: client secret of that app registration. Leave empty to use the managed identity instead.')
@secure()
param graphClientSecret string = ''

@description('Testing only: send every e-mail to this address instead of the real recipients. Empty in production.')
param emailRedirectTo string = ''

var suffix = uniqueString(resourceGroup().id)
var names = {
  identity: 'id-${prefix}'
  logs: 'log-${prefix}'
  env: 'cae-${prefix}'
  acr: toLower('acr${prefix}${suffix}')
  sql: 'sql-${prefix}-${suffix}'
  storage: toLower(take('st${prefix}${suffix}', 24))
  redis: 'redis-${prefix}-${suffix}'
  acs: 'acs-${prefix}-${suffix}'
  email: 'email-${prefix}-${suffix}'
  kv: take('kv-${prefix}-${suffix}', 24)
}
var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  blobContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
}

// ------------------------------------------------------------------ identity & monitoring
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.identity
  location: location
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

// ------------------------------------------------------------------ registry
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.acr
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, identity.id, roles.acrPull)
  scope: acr
  properties: { principalId: identity.properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull) }
}

// ------------------------------------------------------------------ Azure SQL (Entra-only, identity is admin)
resource sql 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: names.sql
  location: location
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: names.identity
      sid: identity.properties.principalId
      tenantId: entraTenantId
      principalType: 'Application'
    }
  }
}

resource sqlAllowAzure 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = {
  parent: sql
  name: 'AllowAzureServices'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

resource db 'Microsoft.Sql/servers/databases@2023-08-01-preview' = {
  parent: sql
  name: 'sptracker'
  location: location
  sku: { name: 'GP_S_Gen5_2', tier: 'GeneralPurpose' } // serverless; pauses when idle
  properties: { autoPauseDelay: 60, minCapacity: json('0.5'), zoneRedundant: false, requestedBackupStorageRedundancy: 'Local' }
}

// ------------------------------------------------------------------ Blob storage for credential documents
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: names.storage
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_ZRS' }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false // managed identity only
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    deleteRetentionPolicy: { enabled: true, days: 30 }
    containerDeleteRetentionPolicy: { enabled: true, days: 30 }
    isVersioningEnabled: true
  }
}

resource docsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'credential-documents'
  properties: { publicAccess: 'None' }
}

resource blobRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, identity.id, roles.blobContributor)
  scope: storage
  properties: { principalId: identity.properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobContributor) }
}

// ------------------------------------------------------------------ Redis (Celery broker)
resource redis 'Microsoft.Cache/redis@2024-03-01' = {
  name: names.redis
  location: location
  properties: { sku: { name: 'Basic', family: 'C', capacity: 0 }, enableNonSslPort: false, minimumTlsVersion: '1.2' }
}

// ------------------------------------------------------------------ email (Azure Communication Services)
resource emailService 'Microsoft.Communication/emailServices@2023-04-01' = {
  name: names.email
  location: 'global'
  properties: { dataLocation: 'United States' }
}

resource emailDomain 'Microsoft.Communication/emailServices/domains@2023-04-01' = {
  parent: emailService
  name: 'AzureManagedDomain' // replace with a verified company domain before go-live
  location: 'global'
  properties: { domainManagement: 'AzureManaged', userEngagementTracking: 'Disabled' }
}

resource acs 'Microsoft.Communication/communicationServices@2023-04-01' = {
  name: names.acs
  location: 'global'
  properties: { dataLocation: 'United States', linkedDomains: [emailDomain.id] }
}

// ------------------------------------------------------------------ Key Vault (secrets referenced by the apps)
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: names.kv
  location: location
  properties: {
    tenantId: tenant().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    enablePurgeProtection: true
  }
}

resource kvRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, identity.id, roles.kvSecretsUser)
  scope: kv
  properties: { principalId: identity.properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser) }
}

resource secretRedis 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'redis-url'
  properties: { value: 'rediss://:${redis.listKeys().primaryKey}@${redis.properties.hostName}:6380/0' }
}

resource secretAcs 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'acs-connection-string'
  properties: { value: acs.listKeys().primaryConnectionString }
}

resource secretGraph 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = if (!empty(graphClientSecret)) {
  parent: kv
  name: 'graph-client-secret'
  properties: { value: graphClientSecret }
}

resource secretEntra 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'entra-client-secret'
  properties: { value: entraClientSecret }
}

resource secretJwt 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'jwt-secret'
  properties: { value: jwtSecret }
}

resource secretMcp 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'mcp-api-keys'
  properties: { value: empty(mcpApiKeys) ? 'disabled:none@invalid' : mcpApiKeys }
}

// Grant the app identity access to the existing Azure OpenAI resource when it lives in this resource group.
resource openAi 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (!empty(openAiResourceName)) {
  name: empty(openAiResourceName) ? 'unused' : openAiResourceName
}

resource openAiRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(openAiResourceName)) {
  name: guid(resourceGroup().id, identity.id, roles.openAiUser)
  scope: openAi
  properties: { principalId: identity.properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.openAiUser) }
}

// ------------------------------------------------------------------ Container Apps
resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: names.env
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}

var webFqdn = 'web-${prefix}.${env.properties.defaultDomain}'
var acsSender = 'DoNotReply@${emailDomain.properties.mailFromSenderDomain}'
var graphEnv = emailProvider == 'graph' ? concat([
  { name: 'GRAPH_TENANT_ID', value: graphTenantId }
  { name: 'GRAPH_CLIENT_ID', value: graphClientId }
], empty(graphClientSecret) ? [] : [{ name: 'GRAPH_CLIENT_SECRET', secretRef: 'graph-client-secret' }]) : []
var baseEnv = [
  { name: 'ENVIRONMENT', value: 'prod' }
  { name: 'APP_TIMEZONE', value: 'America/New_York' }
  { name: 'APP_BASE_URL', value: 'https://${webFqdn}' }
  { name: 'CORS_ORIGINS', value: 'https://${webFqdn}' }
  { name: 'DB_ENGINE', value: 'azuresql' }
  { name: 'AZURE_SQL_SERVER', value: sql.properties.fullyQualifiedDomainName }
  { name: 'AZURE_SQL_DATABASE', value: db.name }
  { name: 'AZURE_SQL_AUTH', value: 'managed_identity' }
  { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
  { name: 'AUTH_MODE', value: 'entra' }
  { name: 'ENTRA_TENANT_ID', value: entraTenantId }
  { name: 'ENTRA_CLIENT_ID', value: entraClientId }
  { name: 'ENTRA_CLIENT_SECRET', secretRef: 'entra-client-secret' }
  { name: 'JWT_SECRET', secretRef: 'jwt-secret' }
  { name: 'STORAGE_BACKEND', value: 'azure_blob' }
  { name: 'AZURE_STORAGE_ACCOUNT_URL', value: storage.properties.primaryEndpoints.blob }
  { name: 'AZURE_STORAGE_CONTAINER', value: docsContainer.name }
  { name: 'EMAIL_ENABLED', value: string(emailEnabled) }
  { name: 'EMAIL_PROVIDER', value: emailProvider }
  { name: 'ACS_CONNECTION_STRING', secretRef: 'acs-connection-string' }
  { name: 'EMAIL_SENDER', value: emailProvider == 'graph' ? emailSenderAddress : acsSender }
  { name: 'EMAIL_REDIRECT_TO', value: emailRedirectTo }
  { name: 'NOTIFIER_ENABLED', value: string(notifierEnabled) }
  { name: 'NOTIFIER_AUTO_SEND', value: string(notifierAutoSend) }
  { name: 'REDIS_URL', secretRef: 'redis-url' }
  { name: 'CELERY_ALWAYS_EAGER', value: 'false' }
  { name: 'AZURE_OPENAI_ENDPOINT', value: openAiEndpoint }
  { name: 'AZURE_OPENAI_DEPLOYMENT', value: openAiDeployment }
  { name: 'CONTENT_SAFETY_ENDPOINT', value: contentSafetyEndpoint }
  { name: 'MCP_API_KEYS', secretRef: 'mcp-api-keys' }
  { name: 'SEED_ADMIN_EMAIL', value: seedAdminEmail }
]
var commonEnv = concat(baseEnv, graphEnv)
var baseSecrets = [
  { name: 'redis-url', keyVaultUrl: secretRedis.properties.secretUri, identity: identity.id }
  { name: 'acs-connection-string', keyVaultUrl: secretAcs.properties.secretUri, identity: identity.id }
  { name: 'mcp-api-keys', keyVaultUrl: secretMcp.properties.secretUri, identity: identity.id }
  { name: 'entra-client-secret', keyVaultUrl: secretEntra.properties.secretUri, identity: identity.id }
  { name: 'jwt-secret', keyVaultUrl: secretJwt.properties.secretUri, identity: identity.id }
]
var secrets = concat(baseSecrets, empty(graphClientSecret) ? [] : [
  { name: 'graph-client-secret', keyVaultUrl: secretGraph!.properties.secretUri, identity: identity.id }
])
var registries = [{ server: acr.properties.loginServer, identity: identity.id }]
var backendImage = '${acr.properties.loginServer}/sptracker-api:${imageTag}'
var uami = { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'api-${prefix}'
  location: location
  identity: uami
  dependsOn: [acrPull, kvRole, blobRole]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: false, targetPort: 8000, transport: 'http' }
      registries: registries
      secrets: secrets
    }
    template: {
      // Runs migrations (alembic upgrade head) + reference data on start, then serves the API.
      containers: [{ name: 'api', image: backendImage, env: commonEnv, resources: { cpu: json('0.75'), memory: '1.5Gi' }
        probes: [{ type: 'Readiness', httpGet: { path: '/readyz', port: 8000 }, initialDelaySeconds: 10, periodSeconds: 15 }] }]
      scale: { minReplicas: 1, maxReplicas: 4, rules: [{ name: 'http', http: { metadata: { concurrentRequests: '40' } } }] }
    }
  }
}

resource worker 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'worker-${prefix}'
  location: location
  identity: uami
  dependsOn: [api]
  properties: {
    managedEnvironmentId: env.id
    configuration: { registries: registries, secrets: secrets }
    template: {
      // Exactly one replica: it also runs Celery beat (2 scheduled jobs).
      containers: [{ name: 'worker', image: backendImage, env: commonEnv, resources: { cpu: json('0.5'), memory: '1Gi' }
        command: ['celery', '-A', 'app.worker.celery_app', 'worker', '-B', '--loglevel=INFO', '--concurrency=2'] }]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource mcp 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'mcp-${prefix}'
  location: location
  identity: uami
  dependsOn: [api]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8001, transport: 'http', allowInsecure: false }
      registries: registries
      secrets: secrets
    }
    template: {
      containers: [{ name: 'mcp', image: backendImage, env: commonEnv, resources: { cpu: json('0.5'), memory: '1Gi' }
        command: ['python', '-m', 'app.mcp_server', '--http'] }]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'web-${prefix}'
  location: location
  identity: uami
  dependsOn: [acrPull]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8080, transport: 'http', allowInsecure: false }
      registries: registries
    }
    template: {
      containers: [{ name: 'web', image: '${acr.properties.loginServer}/sptracker-web:${imageTag}', resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [{ name: 'API_UPSTREAM', value: 'http://${api.name}' }] }]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

output webUrl string = 'https://${web.properties.configuration.ingress.fqdn}'
output entraRedirectUri string = 'https://${webFqdn}/api/v1/auth/microsoft/callback'
output mcpUrl string = 'https://${mcp.properties.configuration.ingress.fqdn}/mcp'
output registry string = acr.properties.loginServer
output identityClientId string = identity.properties.clientId
output identityPrincipalId string = identity.properties.principalId
output sqlServer string = sql.properties.fullyQualifiedDomainName
output storageAccount string = storage.name
output emailSender string = emailProvider == 'graph' ? emailSenderAddress : acsSender
