mock_provider "random" {}
mock_provider "time" {}

run "generates_a_secret" {
  command = plan

  assert {
    condition     = random_password.secret.length == 48 && random_password.secret.special == false
    error_message = "The secret should be 48 alphanumeric characters."
  }
}

run "rotation_is_a_keeper" {
  command = plan

  variables {
    rotation = "2"
  }

  assert {
    condition     = random_password.secret.keepers.rotation == "2"
    error_message = "rotation should feed the keepers so changing it generates a new secret."
  }
}

run "no_expiry_by_default" {
  command = plan

  assert {
    condition     = length(time_rotating.secret) == 0 && random_password.secret.keepers.expiry == ""
    error_message = "ttl_days of 0 should create no rotation timer."
  }
}

run "ttl_creates_a_timer" {
  command = plan

  variables {
    ttl_days = 90
  }

  assert {
    condition     = time_rotating.secret[0].rotation_days == 90
    error_message = "ttl_days should set the rotation period in days."
  }
}

run "ttl_rejects_a_negative_value" {
  command = plan

  variables {
    ttl_days = -1
  }

  expect_failures = [var.ttl_days]
}
