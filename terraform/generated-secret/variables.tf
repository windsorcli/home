variable "rotation" {
  description = "Arbitrary string. Changing it generates a new secret."
  type        = string
  default     = ""
}

variable "ttl_days" {
  description = "Days before the secret regenerates. 0 disables expiry."
  type        = number
  default     = 0

  validation {
    condition     = var.ttl_days >= 0 && floor(var.ttl_days) == var.ttl_days
    error_message = "ttl_days must be a whole number of days, 0 or more."
  }
}
