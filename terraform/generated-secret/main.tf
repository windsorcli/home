#-----------------------------------------------------------------------------------------------------------------------
# Setup
#-----------------------------------------------------------------------------------------------------------------------

terraform {
  required_version = ">= 1.12.2"
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.9.1"
    }
    time = {
      source  = "hashicorp/time"
      version = "0.13.1"
    }
  }
}

#-----------------------------------------------------------------------------------------------------------------------
# Secret
#-----------------------------------------------------------------------------------------------------------------------

resource "time_rotating" "secret" {
  count         = var.ttl_days > 0 ? 1 : 0
  rotation_days = var.ttl_days
}

resource "random_password" "secret" {
  length  = 48
  special = false

  keepers = {
    rotation = var.rotation
    expiry   = try(time_rotating.secret[0].rfc3339, "")
  }
}
