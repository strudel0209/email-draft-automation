// ---------------------------------------------------------------------------
// main.bicep – Infrastructure for AI-Assisted Email Automation POC
// Deploy: az deployment group create -g <rg> -f infra/main.bicep -p location=eastus2
// ---------------------------------------------------------------------------

@description('Azure region for all resources')
param location string = resourceGroup().location

@description('Unique suffix for globally-unique resource names')
param uniqueSuffix string = uniqueString(resourceGroup().id)

@description('Azure OpenAI model deployments')
param chatModelName string = 'gpt-4.1'
param embeddingModelName string = 'text-embedding-3-small'

// ---------------------------------------------------------------------------
// Azure OpenAI
// ---------------------------------------------------------------------------
resource openai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: 'oai-email-${uniqueSuffix}'
  location: location
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: {
    publicNetworkAccess: 'Enabled'
    customSubDomainName: 'oai-email-${uniqueSuffix}'
  }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openai
  name: chatModelName
  sku: { name: 'GlobalStandard', capacity: 30 }
  properties: {
    model: { format: 'OpenAI', name: chatModelName, version: '2025-04-14' }
  }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openai
  name: embeddingModelName
  sku: { name: 'GlobalStandard', capacity: 30 }
  properties: {
    model: { format: 'OpenAI', name: embeddingModelName, version: '1' }
  }
  dependsOn: [chatDeployment]
}

// ---------------------------------------------------------------------------
// Azure AI Search
// ---------------------------------------------------------------------------
resource search 'Microsoft.Search/searchServices@2024-06-01-preview' = {
  name: 'srch-email-${uniqueSuffix}'
  location: location
  sku: { name: 'standard' }                     // S1 – required for semantic ranking
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    semanticSearch: 'standard'
    disableLocalAuth: false
  }
}

// ---------------------------------------------------------------------------
// Storage Account (for Function App + blob backups)
// ---------------------------------------------------------------------------
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stemail${uniqueSuffix}'
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
}

// ---------------------------------------------------------------------------
// Application Insights
// ---------------------------------------------------------------------------
resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'ai-email-${uniqueSuffix}'
  location: location
  kind: 'web'
  properties: { Application_Type: 'web' }
}

// ---------------------------------------------------------------------------
// App Service Plan (Consumption)
// ---------------------------------------------------------------------------
resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'plan-email-${uniqueSuffix}'
  location: location
  sku: { name: 'B1', tier: 'Basic' }
  kind: 'functionapp'
  properties: { reserved: true }                 // Linux
}

// ---------------------------------------------------------------------------
// Azure Function App (Python 3.11)
// ---------------------------------------------------------------------------
resource functionApp 'Microsoft.Web/sites@2023-12-01' = {
  name: 'func-email-${uniqueSuffix}'
  location: location
  kind: 'functionapp,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'Python|3.11'
      appSettings: [
        { name: 'AzureWebJobsStorage', value: 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value}' }
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
        { name: 'APPINSIGHTS_INSTRUMENTATIONKEY', value: appInsights.properties.InstrumentationKey }
        { name: 'AZURE_OPENAI_ENDPOINT', value: openai.properties.endpoint }
        { name: 'AZURE_OPENAI_API_KEY', value: openai.listKeys().key1 }
        { name: 'AZURE_OPENAI_CHAT_DEPLOYMENT', value: chatModelName }
        { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: embeddingModelName }
        { name: 'AZURE_SEARCH_ENDPOINT', value: 'https://${search.name}.search.windows.net' }
        { name: 'AZURE_SEARCH_API_KEY', value: search.listAdminKeys().primaryKey }
        { name: 'AZURE_SEARCH_EMAIL_INDEX', value: 'email-qa-index' }
        { name: 'AZURE_SEARCH_MANUALS_INDEX', value: 'product-manuals-index' }
        { name: 'WEBHOOK_NOTIFICATION_URL', value: 'https://func-email-${uniqueSuffix}.azurewebsites.net/api/process_email' }
      ]
    }
  }
}

// ---------------------------------------------------------------------------
// Key Vault
// ---------------------------------------------------------------------------
resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-email-${uniqueSuffix}'
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
  }
}

// ---------------------------------------------------------------------------
// Outputs
// ---------------------------------------------------------------------------
output functionAppName string = functionApp.name
output functionAppUrl string = 'https://${functionApp.properties.defaultHostName}'
output openaiEndpoint string = openai.properties.endpoint
output searchEndpoint string = 'https://${search.name}.search.windows.net'
output keyVaultName string = keyVault.name
output appInsightsName string = appInsights.name
