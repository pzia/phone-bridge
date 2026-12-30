class PhoneBridgeError(RuntimeError):
    """Erreur attendue, présentée sans trace à l'utilisateur."""


class ConfigError(PhoneBridgeError):
    pass


class BackendError(PhoneBridgeError):
    pass
