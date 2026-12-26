"""Dobles de prueba compartidos para la sesión de SQLAlchemy (auditoría
2026-12-24, CAL-3: antes cada archivo tenía su propia copia).

Los filtros y el orden no hacen nada: cada test pasa las filas ya filtradas.
"""


class ConsultaFalsa:
    """Lo que devuelve `db.query(...)`: encadenable, con las filas dadas."""

    def __init__(self, filas=()):
        self.filas = list(filas)

    def _encadenar(self, *_a, **_k):
        return self

    filter = filter_by = options = order_by = join = limit = offset = _encadenar

    def all(self):
        return self.filas

    def first(self):
        return self.filas[0] if self.filas else None

    def count(self):
        return len(self.filas)


class BaseFalsa:
    """Session mínima. `por_modelo` da las filas de cada modelo; `filas`, si
    se pasa, se devuelve para cualquier modelo. Guarda lo que se agrega y borra."""

    def __init__(self, por_modelo=None, filas=None):
        self.por_modelo = por_modelo or {}
        self.filas = filas
        self.agregados, self.borrados = [], []
        self.commits = 0

    def query(self, modelo=None, *_a, **_k):
        return ConsultaFalsa(self.filas if self.filas is not None else self.por_modelo.get(modelo, []))

    def add(self, obj):
        self.agregados.append(obj)

    def delete(self, obj):
        self.borrados.append(obj)

    def commit(self):
        self.commits += 1

    def flush(self):
        pass

    def rollback(self):
        pass

    def refresh(self, _obj):
        pass

    def close(self):
        pass


def uno_o_nada(obj):
    """Filas para una consulta que devuelve `obj` con .first(), o nada si es None."""
    return [obj] if obj is not None else []
