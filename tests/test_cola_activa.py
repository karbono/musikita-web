"""Prueba las funciones reales con una cola aislada, sin iniciar los hilos del servidor."""
import ast
import queue
import re
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask, jsonify, request


@pytest.fixture
def web():
    source = Path(__file__).resolve().parents[1] / 'web.py'
    module = ast.parse(source.read_text())
    functions = {'bajar', 'encolar', 'trabajador', 'recortar_historial'}
    module.body = [f for f in module.body if isinstance(f, ast.FunctionDef) and f.name in functions]
    env = dict(app=Flask(__name__), jsonify=jsonify, request=request, re=re, time=time,
               cola=queue.Queue(), trabajos=[], trabajos_lock=threading.Lock(), MAX_HISTORIAL=40)
    exec(compile(module, str(source), 'exec'), env)
    return env


@pytest.mark.parametrize('modo', ['tema', 'importar'])
def test_activo_no_se_duplica(web, modo):
    def alta(i):
        ref = f'video{i:06d}'
        with web['app'].test_request_context('/api/bajar', method='POST', json={'id': ref}):
            if modo == 'tema':
                return web['bajar']().get_json()
            return web['encolar'](modo, ref, {}, importar=True).get_json()

    alta(0)
    web['trabajos'][0]['estado'] = 'bajando'
    for i in range(1, 62):
        alta(i)
    assert alta(0).get('duplicado') is True
    assert alta(1).get('duplicado') is True
    assert web['cola'].qsize() == 62
    assert len(web['trabajos']) == 62


def test_finalizados_se_acotan_al_terminar_sin_otra_alta(web):
    jobs = [{'id': i, 'ref': str(i), 'modo': 'tema', 'estado': 'en cola'} for i in range(60)]
    web['trabajos'][:] = reversed(jobs)
    # Fin de la simulación justo después de consumir el último trabajo.
    web['cola'] = Mock()
    web['cola'].get.side_effect = jobs
    proc = Mock(stdout=[], returncode=0)
    web.update(YTM_IMPORT='simulado', _cmd_tool=lambda tool, *a: [tool, *a],
               os=Mock(environ={}), subprocess=Mock(Popen=Mock(return_value=proc)),
               leer_informe=lambda _: None)
    with pytest.raises(StopIteration):
        web['trabajador']()
    assert web['cola'].task_done.call_count == 60
    assert all(t['estado'] == 'listo' for t in jobs)
    assert [t['id'] for t in web['trabajos']] == list(range(59, 19, -1))


def test_resultado_lento_sigue_visible_y_no_se_recortan_estados_intermedios(web):
    activos = [{"estado": "bajando"}, {"estado": "en cola"}, {"estado": "procesando"}]
    lentos = [{"estado": "listo", "fin_cola": 80}]
    recientes = [{"estado": "error", "fin_cola": i} for i in range(45, 0, -1)]
    web["trabajos"][:] = activos + recientes + lentos
    web["recortar_historial"]()
    assert web["trabajos"] == activos + recientes[:39] + lentos
