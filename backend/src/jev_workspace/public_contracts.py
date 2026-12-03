"""Stable external aliases, kept importable even if the optional gateway fails."""
LEGACY_BUSINESS_PATHS = {
    "ocr.status": "/v1/ocr/status",
    "ocr.templates": "/v1/ocr/templates",
    "ocr.template_recognize": "/v1/ocr/recognitions",
    "ocr.normalize": "/v1/ocr/images/normalize",
    "ocr.recognize": "/v1/nx/id-cards/recognitions",
    "integration.execute": "/v1/nx/integration/external-executions",
    "integration.command": "/v1/nx/integration/commands",
    "integration.run": "/v1/integrations/runs/{run_id}",
}
