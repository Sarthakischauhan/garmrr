"""Tests never see the model sign-ins of whoever runs them. Reading one can renew it and save it in another format."""

import os
import tempfile

HOME = tempfile.TemporaryDirectory(prefix="garmrr-tests-")
os.environ["SYMPHONY_HOME"] = HOME.name
