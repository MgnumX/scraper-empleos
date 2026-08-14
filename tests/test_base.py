"""Tests deterministas (sin red) de las piezas puras de base.py.

Ejecutar: python -m pytest -v
"""

from base import extract_salary, normalize, normalize_match, palabra_clave_re


class TestNormalizeMatch:
    def test_genero_slash_es(self):
        assert normalize_match("Técnico/a de sonido") == "tecnico de sonido"

    def test_genero_slash_la(self):
        assert normalize_match("Diseñador/a gráfico/a") == "disenador grafico"

    def test_genero_hmd(self):
        assert normalize_match("Operario/a (H/M/D)") == "operario"

    def test_acentos_y_mayusculas(self):
        assert normalize_match("ATENCIÓN AL CLIENTE") == "atencion al cliente"


class TestExtractSalary:
    def test_eur_con_miles(self):
        assert extract_salary("Sueldo: € 24.000 brutos") == "€ 24.000"

    def test_k_sufijo(self):
        assert extract_salary("Salario 30k anual") == "30k"

    def test_sin_salario(self):
        assert extract_salary("A convenir según experiencia") == ""

    def test_none(self):
        assert extract_salary(None) == ""


class TestNormalize:
    def test_none(self):
        assert normalize(None) == ""

    def test_espacios_y_escapados(self):
        assert normalize("  Hola&nbsp;mundo \n con  espacios ") == "Hola mundo con espacios"

    def test_lista(self):
        assert normalize(["a", "b"]) == "a b"


class TestPalabraClaveRe:
    def test_palabra_completa(self):
        import re

        assert re.search(palabra_clave_re("venta"), "ventas de verano") is None
        assert re.search(palabra_clave_re("venta"), "agente de venta") is not None
