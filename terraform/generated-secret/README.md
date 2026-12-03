---
title: generated-secret
description: One generated secret for any app facet.
---

Generates a 48-character alphanumeric secret. A facet runs one copy for
each secret that the user leaves unset. A supplied value replaces
the generated one.

Set `ttl_days` to a whole number to regenerate the secret that often. The
default, 0, never expires the secret. The timer starts at the first apply,
and the secret changes on the first apply after the period ends.

Set `rotation` to any new string to generate a replacement at once. A workload that
reads the secret as an environment variable needs a restart after the Secret
updates.
