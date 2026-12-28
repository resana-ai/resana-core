variable "TAG" { default = "dev" }
variable "REGISTRY" { default = "ghcr.io/resana-ai/resana-core" }
variable "VERSION" { default = "dev" }
variable "REVISION" { default = "unknown" }

group "default" {
  targets = ["core"]
}

target "core" {
  context    = "."
  dockerfile = "Dockerfile"
  platforms  = ["linux/amd64", "linux/arm64"]
  tags       = ["${REGISTRY}:${TAG}"]
  args       = { VERSION = VERSION, REVISION = REVISION }
  attest     = ["type=provenance,mode=max", "type=sbom"]
}
