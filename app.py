import os
import re
import json
import math
from functools import wraps
from flask import Flask, jsonify, request, render_template, session, Response
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from database import (
    get_db,
    init_db,
    is_postgres,
    now_iso,
    new_uuid,
)

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'armadapro-dev-secret-change-in-prod')

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024

_db_inicializado = False


def _row_to_dict(row):
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {k: row[k] for k in row.keys()}


def _rows_to_list(rows):
    return [_row_to_dict(r) for r in rows]


def _limpar_cpf(cpf_raw):
    return re.sub(r'\D', '', str(cpf_raw or ''))


def _garantir_colunas_extras(conn):
    comandos = [
        "ALTER TABLE rodeios ADD COLUMN cancha TEXT DEFAULT ''",
        "ALTER TABLE rodeios ADD COLUMN tamanho_planilha INTEGER DEFAULT 20",
        "ALTER TABLE rodeios ADD COLUMN slug TEXT DEFAULT ''",
        "ALTER TABLE rodeios ADD COLUMN chave_pix TEXT DEFAULT '000.000.000-00 (PIX FAKE DE TESTE)'",
        "ALTER TABLE rodeios ADD COLUMN valor_vida_online REAL DEFAULT 25.0",
        "ALTER TABLE rodeios ADD COLUMN link_pagamento_cartao TEXT DEFAULT ''",
        "ALTER TABLE rodeios ADD COLUMN limite_vidas_cpf INTEGER DEFAULT 0",
        "ALTER TABLE rodeios ADD COLUMN licenca_expira_em TEXT DEFAULT ''",
        "ALTER TABLE usuarios ADD COLUMN rodeio_uuid TEXT DEFAULT ''",
        "ALTER TABLE usuarios ADD COLUMN expira_em TEXT DEFAULT ''",
        "ALTER TABLE inscricoes ADD COLUMN forca TEXT DEFAULT 'A'",
        "ALTER TABLE inscricoes ADD COLUMN origem TEXT DEFAULT 'comissao'",
        "ALTER TABLE inscricoes ADD COLUMN status_aprovacao TEXT DEFAULT 'aprovado'",
        "ALTER TABLE inscricoes ADD COLUMN comprovante_url TEXT DEFAULT ''",
        "ALTER TABLE inscricoes ADD COLUMN cpf TEXT DEFAULT ''",
        "ALTER TABLE regras_forca ADD COLUMN armadas_exigidas INTEGER DEFAULT 0",
        """
        CREATE TABLE IF NOT EXISTS julgamento_armadas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uuid TEXT NOT NULL,
            rodeio_uuid TEXT NOT NULL,
            modalidade_uuid TEXT NOT NULL,
            inscricao_uuid TEXT NOT NULL,
            fase TEXT NOT NULL DEFAULT 'classificatoria',
            numero_armada INTEGER NOT NULL DEFAULT 1,
            resultado TEXT NOT NULL DEFAULT 'positiva',
            updated_at TEXT NOT NULL,
            synced INTEGER NOT NULL DEFAULT 0,
            UNIQUE (inscricao_uuid, fase, numero_armada)
        )
        """,
    ]
    if is_postgres():
        comandos[-1] = """
        CREATE TABLE IF NOT EXISTS julgamento_armadas (
            id SERIAL PRIMARY KEY,
            uuid TEXT NOT NULL,
            rodeio_uuid TEXT NOT NULL,
            modalidade_uuid TEXT NOT NULL,
            inscricao_uuid TEXT NOT NULL,
            fase TEXT NOT NULL DEFAULT 'classificatoria',
            numero_armada INTEGER NOT NULL DEFAULT 1,
            resultado TEXT NOT NULL DEFAULT 'positiva',
            updated_at TEXT NOT NULL,
            synced INTEGER NOT NULL DEFAULT 0,
            UNIQUE (inscricao_uuid, fase, numero_armada)
        )
        """

    for sql in comandos:
        try:
            conn.execute(sql)
            conn.commit()
        except Exception:
            conn.rollback()


def _garantir_forcas_padrao(conn, modalidade_uuid, armadas_class, voltas_mata):
    existentes = conn.execute(
        'SELECT COUNT(*) AS total FROM regras_forca WHERE modalidade_uuid = ?',
        (modalidade_uuid,)
    ).fetchone()
    total = _row_to_dict(existentes)['total'] if existentes else 0
    if total > 0:
        return

    ts = now_iso()
    padroes = [
        ('Força A', 1, armadas_class, armadas_class, max(1, voltas_mata or 1), 'Acertar a volta de mata classifica para a final'),
        ('Força B', 2, max(1, armadas_class - 1), armadas_class, max(1, voltas_mata or 1), 'Acertar a volta de mata classifica para a final'),
        ('Força C', 3, max(1, armadas_class - 2), armadas_class, max(1, voltas_mata or 1), 'Acertar a volta de mata classifica para a final'),
        ('Força D', 4, max(1, armadas_class - 3), armadas_class, max(1, voltas_mata or 1), 'Acertar a volta de mata classifica para a final'),
    ]
    for nome_forca, ordem, exigidas, max_arm, voltas, desc in padroes:
        conn.execute(
            '''
            INSERT INTO regras_forca (
                uuid, modalidade_uuid, nome_forca, ordem_forca,
                armadas_min, armadas_max, armadas_exigidas, voltas_mata_mata,
                premiacao_descricao, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            ''',
            (
                new_uuid(),
                modalidade_uuid,
                nome_forca,
                ordem,
                exigidas,
                max_arm,
                exigidas,
                voltas,
                desc,
                ts,
            )
        )


def _montar_inscricoes_enriquecidas(conn, rodeio_uuid, modalidade_uuid='', forca_filtro=''):
    sql = '''
        SELECT i.*, m.nome AS modalidade_nome, m.valor_inscricao, m.armadas_classificatoria, m.voltas_mata_mata
        FROM inscricoes i
        JOIN modalidades m ON m.uuid = i.modalidade_uuid
        WHERE i.rodeio_uuid = ?
    '''
    params = [rodeio_uuid]
    if modalidade_uuid:
        sql += ' AND i.modalidade_uuid = ?'
        params.append(modalidade_uuid)
    if forca_filtro in ('A', 'B', 'C', 'D'):
        sql += ' AND UPPER(COALESCE(i.forca, ?)) = ?'
        params.extend([forca_filtro, forca_filtro])
    sql += ' ORDER BY m.id ASC, i.numero_ordem ASC, i.id ASC'

    rows = conn.execute(sql, tuple(params)).fetchall()

    regras_map = {}
    for rf in _rows_to_list(conn.execute('SELECT * FROM regras_forca').fetchall()):
        key = (rf['modalidade_uuid'], (rf.get('nome_forca') or '').upper())
        regras_map[key] = rf

    julgamentos = _rows_to_list(
        conn.execute('SELECT * FROM julgamento_armadas WHERE rodeio_uuid = ?', (rodeio_uuid,)).fetchall()
    )
    por_inscricao = {}
    for j in julgamentos:
        por_inscricao.setdefault(j['inscricao_uuid'], []).append(j)

    lista = []
    for r in rows:
        item = _row_to_dict(r)
        forca = (item.get('forca') or 'A').upper()
        item['forca'] = forca
        try:
            item['integrantes'] = json.loads(item.get('integrantes_json') or '[]')
        except Exception:
            item['integrantes'] = []

        rf = regras_map.get((item['modalidade_uuid'], f'FORÇA {forca}')) or regras_map.get((item['modalidade_uuid'], forca))
        exigidas = int(rf['armadas_exigidas']) if (rf and rf.get('armadas_exigidas')) else int(item.get('armadas_classificatoria') or 5)
        total_arm = int(rf['armadas_max']) if (rf and rf.get('armadas_max')) else int(item.get('armadas_classificatoria') or 5)
        voltas_mata = int(rf['voltas_mata_mata']) if (rf and rf.get('voltas_mata_mata')) else int(item.get('voltas_mata_mata') or 1)

        j_itens = por_inscricao.get(item['uuid'], [])
        classif_map = {}
        mata_map = {}
        for j in j_itens:
            if j.get('fase') == 'mata_mata':
                mata_map[int(j.get('numero_armada') or 1)] = j.get('resultado')
            else:
                classif_map[int(j.get('numero_armada') or 1)] = j.get('resultado')

        armadas_lancadas = []
        acertos_class = 0
        erros_class = 0
        for n in range(1, total_arm + 1):
            res = classif_map.get(n)
            if res == 'positiva':
                acertos_class += 1
            elif res == 'negativa':
                erros_class += 1
            armadas_lancadas.append({
                'numero': n,
                'resultado': res,
            })

        bateu_meta = acertos_class >= exigidas

        mata_voltas = []
        acertos_mata = 0
        erros_mata = 0
        for v in range(1, voltas_mata + 1):
            res_m = mata_map.get(v)
            if res_m == 'positiva':
                acertos_mata += 1
            elif res_m == 'negativa':
                erros_mata += 1
            mata_voltas.append({
                'volta': v,
                'resultado': res_m,
            })

        if not bateu_meta:
            status_fase = 'em_classificatoria'
            status_label = 'Na Classificatória'
            classificado_final = False
        else:
            if erros_mata > 0:
                status_fase = 'eliminado_mata'
                status_label = 'Fora na Volta de Mata'
                classificado_final = False
            elif acertos_mata >= voltas_mata and voltas_mata > 0:
                status_fase = 'classificado_final'
                status_label = 'CLASSIFICADO P/ FINAL'
                classificado_final = True
            else:
                status_fase = 'volta_mata'
                status_label = 'Na Volta de Mata (Decisiva)'
                classificado_final = False

        item['armadas_exigidas'] = exigidas
        item['armadas_total'] = total_arm
        item['voltas_mata_mata'] = voltas_mata
        item['armadas_lancadas'] = armadas_lancadas
        item['acertos_classificatoria'] = acertos_class
        item['erros_classificatoria'] = erros_class
        item['bateu_meta_forca'] = bateu_meta
        item['mata_voltas'] = mata_voltas
        item['acertos_mata'] = acertos_mata
        item['erros_mata'] = erros_mata
        item['status_fase'] = status_fase
        item['status_label'] = status_label
        item['classificado_final'] = classificado_final

        lista.append(item)
    return lista


def garantir_init_db(forcar=False):
    global _db_inicializado
    if _db_inicializado and not forcar:
        return
    init_db()
    conn = get_db()
    pg = is_postgres()
    bool_true = 'TRUE' if pg else '1'
    try:
        _garantir_colunas_extras(conn)

        admin_email = (os.environ.get('ADMIN_EMAIL') or 'admin@armadapro.com.br').strip().lower()
        admin_senha = os.environ.get('ADMIN_PASSWORD') or 'Armada@2026'
        admin_nome = os.environ.get('ADMIN_NAME') or 'Administrador ArmadaPro'

        existente = conn.execute(
            'SELECT id FROM usuarios WHERE LOWER(email) = ?',
            (admin_email,)
        ).fetchone()

        if not existente:
            conn.execute(
                f'''
                INSERT INTO usuarios (uuid, nome, email, senha_hash, perfil, ativo, updated_at, synced)
                VALUES (?, ?, ?, ?, 'admin', {bool_true}, ?, {bool_true})
                ''',
                (new_uuid(), admin_nome, admin_email, generate_password_hash(admin_senha), now_iso())
            )
        conn.commit()
        _db_inicializado = True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.before_request
def _before_request():
    if request.path == '/health':
        return
    garantir_init_db()


def login_obrigatorio(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('usuario_id'):
            return jsonify({'erro': 'Autenticação necessária'}), 401
        return fn(*args, **kwargs)
    return wrapper


@app.route('/health', methods=['GET'])
def health():
    return jsonify({
        'status': 'ok',
        'engine': 'postgresql' if is_postgres() else 'sqlite',
        'timestamp': now_iso(),
    }), 200


@app.route('/', methods=['GET'])
def index():
    return render_template('index.html')


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    senha = data.get('senha') or ''

    if not email or not senha:
        return jsonify({'erro': 'Informe e-mail e senha'}), 400

    conn = get_db()
    try:
        user = _row_to_dict(
            conn.execute('SELECT * FROM usuarios WHERE LOWER(email) = ?', (email,)).fetchone()
        )
        if not user or not check_password_hash(user['senha_hash'], senha):
            return jsonify({'erro': 'Credenciais inválidas'}), 401
        if not user.get('ativo'):
            return jsonify({'erro': 'Usuário inativo'}), 403

        session['usuario_id'] = user['id']
        session['usuario_uuid'] = user['uuid']
        session['usuario_nome'] = user['nome']
        session['usuario_perfil'] = user['perfil']

        return jsonify({
            'ok': True,
            'usuario': {
                'uuid': user['uuid'],
                'nome': user['nome'],
                'email': user['email'],
                'perfil': user['perfil'],
            }
        }), 200
    finally:
        conn.close()


@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({'ok': True}), 200


@app.route('/api/auth/me', methods=['GET'])
def api_me():
    if not session.get('usuario_id'):
        return jsonify({'autenticado': False}), 200
    return jsonify({
        'autenticado': True,
        'usuario': {
            'uuid': session.get('usuario_uuid'),
            'nome': session.get('usuario_nome'),
            'perfil': session.get('usuario_perfil'),
        }
    }), 200


@app.route('/api/rodeios', methods=['GET', 'POST'])
def api_rodeios():
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        if request.method == 'GET':
            rows = conn.execute('SELECT * FROM rodeios ORDER BY id DESC').fetchall()
            lista = []
            for r in rows:
                d = _row_to_dict(r)
                d['tamanho_planilha'] = int(d.get('tamanho_planilha') or 20)
                d['valor_vida_online'] = float(d.get('valor_vida_online') if d.get('valor_vida_online') is not None else 25.0)
                d['chave_pix'] = d.get('chave_pix') or '000.000.000-00 (PIX FAKE DE TESTE)'
                d['limite_vidas_cpf'] = int(d.get('limite_vidas_cpf') or 0)
                d['link_pagamento_cartao'] = (d.get('link_pagamento_cartao') or '').strip()
                lista.append(d)
            return jsonify({'rodeios': lista}), 200

        data = request.get_json(silent=True) or {}
        nome = (data.get('nome') or '').strip()
        if not nome:
            return jsonify({'erro': 'Nome do rodeio é obrigatório'}), 400

        uid = new_uuid()
        ts = now_iso()
        cancha = (data.get('cancha') or '').strip()
        tipo_rodeio = (data.get('tipo_rodeio') or 'Rodeio Crioulo').strip()
        parque = (data.get('parque') or '').strip()
        cidade = (data.get('cidade') or '').strip()
        uf = (data.get('uf') or 'RS').strip().upper()
        data_inicio = (data.get('data_inicio') or '').strip()
        data_fim = (data.get('data_fim') or '').strip()
        obs = (data.get('observacoes_regulamento') or '').strip()
        tamanho_planilha = max(1, min(200, int(data.get('tamanho_planilha') or 20)))
        chave_pix = (data.get('chave_pix') or '').strip() or '000.000.000-00 (PIX FAKE DE TESTE)'
        valor_vida_online = float(
            data.get('valor_vida_online')
            if data.get('valor_vida_online') not in (None, '')
            else 25.0
        )
        link_pagamento_cartao = (data.get('link_pagamento_cartao') or '').strip()
        limite_vidas_cpf = max(0, int(data.get('limite_vidas_cpf') or 0))
        slug = f"{_gerar_slug(nome)}-{uid[:6]}"

        conn.execute(
            '''
            INSERT INTO rodeios (
                uuid, nome, tipo_rodeio, parque, cancha, tamanho_planilha, slug,
                chave_pix, valor_vida_online, link_pagamento_cartao, limite_vidas_cpf,
                cidade, uf, data_inicio, data_fim, observacoes_regulamento, status, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            ''',
            (
                uid,
                nome,
                tipo_rodeio,
                parque,
                cancha,
                tamanho_planilha,
                slug,
                chave_pix,
                valor_vida_online,
                link_pagamento_cartao,
                limite_vidas_cpf,
                cidade,
                uf,
                data_inicio,
                data_fim,
                obs,
                (data.get('status') or 'em_andamento').strip(),
                ts,
            )
        )

        conn.commit()
        criado = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (uid,)).fetchone())
        criado['tamanho_planilha'] = int(criado.get('tamanho_planilha') or tamanho_planilha)
        criado['valor_vida_online'] = float(criado.get('valor_vida_online') if criado.get('valor_vida_online') is not None else valor_vida_online)
        criado['chave_pix'] = criado.get('chave_pix') or chave_pix
        criado['limite_vidas_cpf'] = int(criado.get('limite_vidas_cpf') or 0)
        criado['link_pagamento_cartao'] = (criado.get('link_pagamento_cartao') or '').strip()
        return jsonify({'ok': True, 'rodeio': criado}), 201
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/planilha-config', methods=['PATCH'])
def api_rodeio_planilha_config(rodeio_uuid):
    conn = get_db()
    try:
        rodeio = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone())
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        _garantir_colunas_extras(conn)
        data = request.get_json(silent=True) or {}
        tamanho = max(1, min(200, int(data.get('tamanho_planilha') or 20)))

        conn.execute(
            'UPDATE rodeios SET tamanho_planilha = ?, updated_at = ?, synced = 0 WHERE uuid = ?',
            (tamanho, now_iso(), rodeio_uuid)
        )
        conn.commit()
        return jsonify({'ok': True, 'tamanho_planilha': tamanho}), 200
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/modalidades', methods=['GET', 'POST'])
def api_modalidades(rodeio_uuid):
    conn = get_db()
    try:
        rodeio = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone())
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        _garantir_colunas_extras(conn)

        if request.method == 'GET':
            mods = _rows_to_list(
                conn.execute('SELECT * FROM modalidades WHERE rodeio_uuid = ? ORDER BY id ASC', (rodeio_uuid,)).fetchall()
            )
            for m in mods:
                _garantir_forcas_padrao(
                    conn,
                    m['uuid'],
                    int(m.get('armadas_classificatoria') or 5),
                    int(m.get('voltas_mata_mata') or 1),
                )
                forcas = _rows_to_list(
                    conn.execute(
                        'SELECT * FROM regras_forca WHERE modalidade_uuid = ? ORDER BY ordem_forca ASC, id ASC',
                        (m['uuid'],)
                    ).fetchall()
                )
                for f in forcas:
                    if not f.get('armadas_exigidas'):
                        f['armadas_exigidas'] = f.get('armadas_min') or m.get('armadas_classificatoria') or 1
                m['regras_forca'] = forcas
            conn.commit()
            return jsonify({'modalidades': mods}), 200

        data = request.get_json(silent=True) or {}
        nome = (data.get('nome') or '').strip()
        if not nome:
            return jsonify({'erro': 'Nome da modalidade é obrigatório'}), 400

        uid = new_uuid()
        ts = now_iso()
        integrantes = max(1, int(data.get('integrantes_por_equipe') or 2))
        valor = float(data.get('valor_inscricao') or 0)
        armadas_class = max(1, int(data.get('armadas_classificatoria') or 5))
        voltas_mata = max(1, int(data.get('voltas_mata_mata') or 1))
        desempate = (data.get('criterio_desempate') or 'volta_mata_classificatoria').strip()

        conn.execute(
            '''
            INSERT INTO modalidades (
                uuid, rodeio_uuid, nome, integrantes_por_equipe, valor_inscricao,
                armadas_classificatoria, voltas_mata_mata, criterio_desempate, ativa, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0)
            ''',
            (uid, rodeio_uuid, nome, integrantes, valor, armadas_class, voltas_mata, desempate, ts)
        )

        _garantir_forcas_padrao(conn, uid, armadas_class, voltas_mata)

        conn.commit()
        criada = _row_to_dict(conn.execute('SELECT * FROM modalidades WHERE uuid = ?', (uid,)).fetchone())
        criada['regras_forca'] = _rows_to_list(
            conn.execute('SELECT * FROM regras_forca WHERE modalidade_uuid = ? ORDER BY ordem_forca ASC', (uid,)).fetchall()
        )
        return jsonify({'ok': True, 'modalidade': criada}), 201
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/forcas/<forca_uuid>', methods=['PATCH'])
def api_atualizar_forca(forca_uuid):
    conn = get_db()
    try:
        forca = _row_to_dict(conn.execute('SELECT * FROM regras_forca WHERE uuid = ?', (forca_uuid,)).fetchone())
        if not forca:
            return jsonify({'erro': 'Força não encontrada'}), 404

        _garantir_colunas_extras(conn)
        data = request.get_json(silent=True) or {}

        exigidas = max(
            1,
            int(data.get('armadas_exigidas') if data.get('armadas_exigidas') not in (None, '')
                else (forca.get('armadas_exigidas') or forca.get('armadas_min') or 1))
        )
        max_arm = max(
            exigidas,
            int(data.get('armadas_max') if data.get('armadas_max') not in (None, '')
                else (forca.get('armadas_max') or exigidas))
        )
        voltas_mata = max(
            1,
            int(data.get('voltas_mata_mata') if data.get('voltas_mata_mata') not in (None, '')
                else (forca.get('voltas_mata_mata') or 1))
        )

        conn.execute(
            '''
            UPDATE regras_forca
            SET armadas_min = ?, armadas_max = ?, armadas_exigidas = ?,
                voltas_mata_mata = ?, updated_at = ?, synced = 0
            WHERE uuid = ?
            ''',
            (exigidas, max_arm, exigidas, voltas_mata, now_iso(), forca_uuid)
        )
        conn.commit()
        atualizada = _row_to_dict(conn.execute('SELECT * FROM regras_forca WHERE uuid = ?', (forca_uuid,)).fetchone())
        return jsonify({'ok': True, 'forca': atualizada}), 200
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/inscricoes', methods=['GET', 'POST'])
def api_inscricoes(rodeio_uuid):
    conn = get_db()
    try:
        rodeio = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone())
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        _garantir_colunas_extras(conn)

        if request.method == 'GET':
            modalidade_uuid = (request.args.get('modalidade_uuid') or '').strip()
            forca_filtro = (request.args.get('forca') or '').strip().upper()
            lista = _montar_inscricoes_enriquecidas(conn, rodeio_uuid, modalidade_uuid, forca_filtro)
            return jsonify({'inscricoes': lista}), 200

        data = request.get_json(silent=True) or {}
        modalidade_uuid = (data.get('modalidade_uuid') or '').strip()
        if not modalidade_uuid:
            return jsonify({'erro': 'Selecione a modalidade'}), 400

        forca = (data.get('forca') or 'A').strip().upper()
        if forca not in ('A', 'B', 'C', 'D'):
            return jsonify({'erro': 'Selecione uma força válida (A, B, C ou D)'}), 400

        mod = _row_to_dict(
            conn.execute(
                'SELECT * FROM modalidades WHERE uuid = ? AND rodeio_uuid = ?',
                (modalidade_uuid, rodeio_uuid)
            ).fetchone()
        )
        if not mod:
            return jsonify({'erro': 'Modalidade não encontrada neste rodeio'}), 404

        integrantes_raw = data.get('integrantes') or []
        integrantes = []
        for idx in range(mod['integrantes_por_equipe']):
            comp = integrantes_raw[idx] if idx < len(integrantes_raw) else {}
            nome_comp = (comp.get('nome') or '').strip()
            if not nome_comp:
                return jsonify({'erro': f'Informe o nome do laçador #{idx + 1}'}), 400
            ctg_comp = (comp.get('ctg_piquete') or '').strip()
            cidade_comp = (comp.get('cidade') or '').strip()
            telefone_comp = (comp.get('telefone') or '').strip()

            comp_uuid = new_uuid()
            ts_comp = now_iso()
            conn.execute(
                '''
                INSERT INTO competidores (uuid, nome, cidade, ctg_piquete, telefone, updated_at, synced)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                ''',
                (comp_uuid, nome_comp, cidade_comp, ctg_comp, telefone_comp, ts_comp)
            )
            integrantes.append({
                'competidor_uuid': comp_uuid,
                'nome': nome_comp,
                'ctg_piquete': ctg_comp,
                'cidade': cidade_comp,
                'telefone': telefone_comp,
            })

        nome_equipe = (data.get('nome_equipe') or '').strip()
        if not nome_equipe:
            nome_equipe = ' / '.join(i['nome'] for i in integrantes)

        max_row = _row_to_dict(
            conn.execute(
                'SELECT COALESCE(MAX(numero_ordem), 0) AS max_ordem FROM inscricoes WHERE modalidade_uuid = ?',
                (modalidade_uuid,)
            ).fetchone()
        )
        proxima_ordem = int(max_row['max_ordem'] or 0) + 1

        status_pgto = (data.get('status_pagamento') or 'pendente').strip()
        forma_pgto = (data.get('forma_pagamento') or '').strip()
        valor_pago = float(
            data.get('valor_pago')
            if data.get('valor_pago') not in (None, '')
            else (mod['valor_inscricao'] if status_pgto == 'pago' else 0)
        )

        insc_uid = new_uuid()
        ts = now_iso()

        conn.execute(
            '''
            INSERT INTO inscricoes (
                uuid, rodeio_uuid, modalidade_uuid, forca, numero_ordem, nome_equipe,
                integrantes_json, valor_pago, status_pagamento, forma_pagamento,
                status_competicao, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'inscrito', ?, 0)
            ''',
            (
                insc_uid,
                rodeio_uuid,
                modalidade_uuid,
                forca,
                proxima_ordem,
                nome_equipe,
                json.dumps(integrantes, ensure_ascii=False),
                valor_pago,
                status_pgto,
                forma_pgto,
                ts,
            )
        )

        conn.execute(
            '''
            INSERT INTO mangueira_chamadas (
                uuid, rodeio_uuid, modalidade_uuid, inscricao_uuid,
                fase, volta_numero, ordem_chamada, status_mangueira, updated_at, synced
            )
            VALUES (?, ?, ?, ?, 'classificatoria', 1, ?, 'aguardando', ?, 0)
            ''',
            (new_uuid(), rodeio_uuid, modalidade_uuid, insc_uid, proxima_ordem, ts)
        )

        conn.commit()
        criada = _row_to_dict(conn.execute('SELECT * FROM inscricoes WHERE uuid = ?', (insc_uid,)).fetchone())
        criada['forca'] = forca
        criada['integrantes'] = integrantes
        return jsonify({'ok': True, 'inscricao': criada}), 201
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/inscricoes/<inscricao_uuid>/armada', methods=['POST'])
def api_lancar_armada(inscricao_uuid):
    conn = get_db()
    try:
        insc = _row_to_dict(conn.execute('SELECT * FROM inscricoes WHERE uuid = ?', (inscricao_uuid,)).fetchone())
        if not insc:
            return jsonify({'erro': 'Inscrição não encontrada'}), 404

        _garantir_colunas_extras(conn)
        data = request.get_json(silent=True) or {}
        fase = (data.get('fase') or 'classificatoria').strip()
        if fase not in ('classificatoria', 'mata_mata'):
            fase = 'classificatoria'
        numero_armada = max(1, int(data.get('numero_armada') or 1))
        resultado = (data.get('resultado') or '').strip().lower()

        ts = now_iso()
        if resultado in ('positiva', 'negativa'):
            existente = _row_to_dict(
                conn.execute(
                    '''
                    SELECT id FROM julgamento_armadas
                    WHERE inscricao_uuid = ? AND fase = ? AND numero_armada = ?
                    ''',
                    (inscricao_uuid, fase, numero_armada)
                ).fetchone()
            )
            if existente:
                conn.execute(
                    '''
                    UPDATE julgamento_armadas
                    SET resultado = ?, updated_at = ?, synced = 0
                    WHERE inscricao_uuid = ? AND fase = ? AND numero_armada = ?
                    ''',
                    (resultado, ts, inscricao_uuid, fase, numero_armada)
                )
            else:
                conn.execute(
                    '''
                    INSERT INTO julgamento_armadas (
                        uuid, rodeio_uuid, modalidade_uuid, inscricao_uuid,
                        fase, numero_armada, resultado, updated_at, synced
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    ''',
                    (
                        new_uuid(),
                        insc['rodeio_uuid'],
                        insc['modalidade_uuid'],
                        inscricao_uuid,
                        fase,
                        numero_armada,
                        resultado,
                        ts,
                    )
                )
        else:
            conn.execute(
                '''
                DELETE FROM julgamento_armadas
                WHERE inscricao_uuid = ? AND fase = ? AND numero_armada = ?
                ''',
                (inscricao_uuid, fase, numero_armada)
            )

        conn.commit()
        atualizados = _montar_inscricoes_enriquecidas(conn, insc['rodeio_uuid'])
        item = next((x for x in atualizados if x['uuid'] == inscricao_uuid), None)
        return jsonify({'ok': True, 'inscricao': item}), 200
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/planilhas', methods=['GET'])
def api_planilhas_rodeio(rodeio_uuid):
    conn = get_db()
    try:
        rodeio = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone())
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        _garantir_colunas_extras(conn)
        tamanho_padrao = int(rodeio.get('tamanho_planilha') or 20)
        tamanho_planilha = max(1, min(200, int(request.args.get('tamanho') or tamanho_padrao)))
        modalidade_uuid = (request.args.get('modalidade_uuid') or '').strip()

        itens = _montar_inscricoes_enriquecidas(conn, rodeio_uuid, modalidade_uuid, '')

        planilhas = []
        total_planilhas = math.ceil(len(itens) / tamanho_planilha) if itens else 0
        for idx in range(total_planilhas):
            inicio = idx * tamanho_planilha
            fim = inicio + tamanho_planilha
            lote = itens[inicio:fim]
            planilhas.append({
                'numero_planilha': idx + 1,
                'titulo': f'Planilha {idx + 1:02d}',
                'faixa_ordem': f"#{lote[0]['numero_ordem']} ao #{lote[-1]['numero_ordem']}",
                'quantidade_equipes': len(lote),
                'capacidade_maxima': tamanho_planilha,
                'inscricoes': lote,
            })

        return jsonify({
            'rodeio_uuid': rodeio_uuid,
            'tamanho_planilha': tamanho_planilha,
            'total_inscricoes': len(itens),
            'total_planilhas': total_planilhas,
            'planilhas': planilhas,
        }), 200
    except Exception as exc:
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/painel-aovivo', methods=['GET'])
def api_painel_aovivo(rodeio_uuid):
    conn = get_db()
    try:
        rodeio = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone())
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        _garantir_colunas_extras(conn)
        modalidade_uuid = (request.args.get('modalidade_uuid') or '').strip()
        itens = _montar_inscricoes_enriquecidas(conn, rodeio_uuid, modalidade_uuid, '')

        por_forca = {}
        for letra in ('A', 'B', 'C', 'D'):
            grupo = [x for x in itens if x['forca'] == letra]
            em_mata = [x for x in grupo if x['status_fase'] == 'volta_mata']
            finalistas = [x for x in grupo if x['classificado_final']]
            eliminados_mata = [x for x in grupo if x['status_fase'] == 'eliminado_mata']
            por_forca[letra] = {
                'forca': letra,
                'total_inscritos': len(grupo),
                'bateu_meta': len([x for x in grupo if x['bateu_meta_forca']]),
                'em_volta_mata': len(em_mata),
                'finalistas': finalistas,
                'eliminados_mata': eliminados_mata,
                'equipes': grupo,
            }

        todos_finalistas = [x for x in itens if x['classificado_final']]
        todos_em_mata = [x for x in itens if x['status_fase'] == 'volta_mata']

        return jsonify({
            'rodeio': rodeio,
            'total_inscricoes': len(itens),
            'total_em_volta_mata': len(todos_em_mata),
            'total_finalistas': len(todos_finalistas),
            'em_volta_mata': todos_em_mata,
            'finalistas': todos_finalistas,
            'por_forca': por_forca,
            'inscricoes': itens,
        }), 200
    except Exception as exc:
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/inscricoes/<inscricao_uuid>/pagamento', methods=['PATCH'])
def api_atualizar_pagamento(inscricao_uuid):
    conn = get_db()
    try:
        insc = _row_to_dict(conn.execute('SELECT * FROM inscricoes WHERE uuid = ?', (inscricao_uuid,)).fetchone())
        if not insc:
            return jsonify({'erro': 'Inscrição não encontrada'}), 404

        data = request.get_json(silent=True) or {}
        status_pgto = (data.get('status_pagamento') or insc['status_pagamento']).strip()
        forma_pgto = (
            data.get('forma_pagamento')
            if data.get('forma_pagamento') is not None
            else (insc.get('forma_pagamento') or '')
        ).strip()
        valor_pago = float(
            data.get('valor_pago')
            if data.get('valor_pago') is not None
            else insc['valor_pago']
        )

        conn.execute(
            '''
            UPDATE inscricoes
            SET status_pagamento = ?, forma_pagamento = ?, valor_pago = ?, updated_at = ?, synced = 0
            WHERE uuid = ?
            ''',
            (status_pgto, forma_pgto, valor_pago, now_iso(), inscricao_uuid)
        )
        conn.commit()
        return jsonify({'ok': True}), 200
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/sync/status', methods=['GET'])
def api_sync_status():
    conn = get_db()
    try:
        pendentes = {}
        for tbl in ('rodeios', 'modalidades', 'regras_forca', 'competidores', 'inscricoes', 'mangueira_chamadas', 'armadas', 'julgamento_armadas'):
            try:
                row = conn.execute(f'SELECT COUNT(*) AS total FROM {tbl} WHERE synced = 0').fetchone()
                pendentes[tbl] = _row_to_dict(row)['total']
            except Exception:
                pendentes[tbl] = 0
        ultimo_log = _row_to_dict(conn.execute('SELECT * FROM sync_log ORDER BY id DESC LIMIT 1').fetchone())
        return jsonify({
            'engine': 'postgresql' if is_postgres() else 'sqlite_local',
            'pendentes_sync': pendentes,
            'total_pendentes': sum(pendentes.values()),
            'ultimo_sync': ultimo_log,
        }), 200
    finally:
        conn.close()


def _gerar_slug(texto):
    s = (texto or '').lower().strip()
    s = re.sub(r'[^a-z0-9]+', '-', s)
    return s.strip('-') or f"rodeio-{new_uuid()[:6]}"


def _garantir_slug_rodeio(conn, rodeio):
    if rodeio.get('slug'):
        return rodeio['slug']
    slug = f"{_gerar_slug(rodeio['nome'])}-{rodeio['uuid'][:6]}"
    conn.execute(
        'UPDATE rodeios SET slug = ?, updated_at = ? WHERE uuid = ?',
        (slug, now_iso(), rodeio['uuid'])
    )
    conn.commit()
    return slug


@app.route('/inscricao/<slug>', methods=['GET'])
def pagina_inscricao_publica(slug):
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        rodeio = _row_to_dict(
            conn.execute('SELECT * FROM rodeios WHERE slug = ?', (slug,)).fetchone()
        )
        if not rodeio:
            return "Rodeio não encontrado ou link inválido.", 404
        rodeio['limite_vidas_cpf'] = int(rodeio.get('limite_vidas_cpf') or 0)
        rodeio['link_pagamento_cartao'] = (rodeio.get('link_pagamento_cartao') or '').strip()
        modalidades = _rows_to_list(
            conn.execute(
                'SELECT * FROM modalidades WHERE rodeio_uuid = ? ORDER BY id ASC',
                (rodeio['uuid'],)
            ).fetchall()
        )
        return render_template('inscricao_publica.html', rodeio=rodeio, modalidades=modalidades)
    finally:
        conn.close()


@app.route('/api/publico/inscricao/<slug>', methods=['POST'])
@app.route('/api/publico/rodeios/<slug>/inscricoes', methods=['POST'])
def api_publico_inscricao(slug):
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        rodeio = _row_to_dict(
            conn.execute('SELECT * FROM rodeios WHERE slug = ?', (slug,)).fetchone()
        )
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404

        nome_equipe_form = (request.form.get('nome_equipe') or '').strip()
        nome = (request.form.get('nome') or '').strip()
        sobrenome = (request.form.get('sobrenome') or '').strip()
        if not nome and nome_equipe_form:
            partes = nome_equipe_form.split(' ', 1)
            nome = partes[0]
            sobrenome = partes[1] if len(partes) > 1 else ''

        cpf = _limpar_cpf(request.form.get('cpf') or '')
        if len(cpf) != 11:
            return jsonify({'erro': 'Informe um CPF válido com 11 dígitos.'}), 400

        piquete = (request.form.get('piquete') or request.form.get('ctg_piquete') or '').strip()
        cidade_form = (request.form.get('cidade') or rodeio.get('cidade') or '').strip()
        telefone_form = (request.form.get('telefone') or '').strip()
        forca = (request.form.get('forca') or 'A').strip().upper()
        vidas = max(1, min(20, int(request.form.get('vidas') or 1)))
        modalidade_uuid = (request.form.get('modalidade_uuid') or '').strip()

        if not nome:
            return jsonify({'erro': 'Informe o nome do laçador ou equipe'}), 400
        if forca not in ('A', 'B', 'C', 'D'):
            forca = 'A'

        limite_vidas_cpf = int(rodeio.get('limite_vidas_cpf') or 0)
        if limite_vidas_cpf > 0:
            row_cpf = _row_to_dict(
                conn.execute(
                    '''
                    SELECT COUNT(*) AS total
                    FROM inscricoes
                    WHERE rodeio_uuid = ? AND cpf = ?
                    ''',
                    (rodeio['uuid'], cpf)
                ).fetchone()
            )
            ja_inscritas = int(row_cpf['total'] or 0) if row_cpf else 0
            if ja_inscritas + vidas > limite_vidas_cpf:
                restantes = max(0, limite_vidas_cpf - ja_inscritas)
                return jsonify({
                    'erro': f'Limite de {limite_vidas_cpf} vida(s) por CPF atingido. Este CPF já possui {ja_inscritas} inscrição(ões) e pode registrar no máximo mais {restantes}.'
                }), 400

        if not modalidade_uuid:
            mod = _row_to_dict(
                conn.execute(
                    'SELECT * FROM modalidades WHERE rodeio_uuid = ? ORDER BY id ASC LIMIT 1',
                    (rodeio['uuid'],)
                ).fetchone()
            )
        else:
            mod = _row_to_dict(
                conn.execute(
                    'SELECT * FROM modalidades WHERE uuid = ? AND rodeio_uuid = ?',
                    (modalidade_uuid, rodeio['uuid'])
                ).fetchone()
            )
        if not mod:
            return jsonify({'erro': 'Nenhuma modalidade configurada para este rodeio'}), 400

        comprovante_url = ''
        arquivo = request.files.get('comprovante')
        if arquivo and arquivo.filename:
            nome_seguro = secure_filename(f"{new_uuid()[:8]}_{arquivo.filename}")
            caminho = os.path.join(app.config['UPLOAD_FOLDER'], nome_seguro)
            arquivo.save(caminho)
            comprovante_url = f"/static/uploads/{nome_seguro}"

        nome_completo = nome_equipe_form or f"{nome} {sobrenome}".strip()
        valor_unit = float(mod.get('valor_inscricao') or rodeio.get('valor_vida_online') or 25.0)
        valor_total = round(valor_unit * vidas, 2)
        ts = now_iso()

        max_row = _row_to_dict(
            conn.execute(
                'SELECT COALESCE(MAX(numero_ordem), 0) AS max_ordem FROM inscricoes WHERE modalidade_uuid = ?',
                (mod['uuid'],)
            ).fetchone()
        )
        proxima_ordem = int(max_row['max_ordem'] or 0) + 1

        criadas = []
        for i in range(vidas):
            insc_uid = new_uuid()
            comp_uid = new_uuid()
            conn.execute(
                '''
                INSERT INTO competidores (uuid, nome, cidade, ctg_piquete, telefone, updated_at, synced)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                ''',
                (comp_uid, nome_completo, cidade_form, piquete, telefone_form, ts)
            )
            integrantes = [{
                'competidor_uuid': comp_uid,
                'nome': nome_completo,
                'ctg_piquete': piquete,
                'cidade': cidade_form,
                'telefone': telefone_form,
                'cpf': cpf,
            }]
            titulo_vida = f"{nome_completo} (Vida {i + 1}/{vidas})" if vidas > 1 else nome_completo
            conn.execute(
                '''
                INSERT INTO inscricoes (
                    uuid, rodeio_uuid, modalidade_uuid, forca, numero_ordem, nome_equipe,
                    integrantes_json, valor_pago, status_pagamento, forma_pagamento,
                    status_competicao, origem, status_aprovacao, comprovante_url, cpf, updated_at, synced
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pendente', 'PIX', 'inscrito', 'link_publico', 'aguardando_aprovacao', ?, ?, ?, 0)
                ''',
                (
                    insc_uid,
                    rodeio['uuid'],
                    mod['uuid'],
                    forca,
                    proxima_ordem + i,
                    titulo_vida,
                    json.dumps(integrantes, ensure_ascii=False),
                    valor_unit,
                    comprovante_url,
                    cpf,
                    ts,
                )
            )
            criadas.append(insc_uid)

        conn.commit()
        return jsonify({
            'ok': True,
            'mensagem': f'{vidas} vida(s) enviada(s) para aprovação da comissão!',
            'valor_total': valor_total,
            'inscricoes': criadas,
        }), 201
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/link-publico', methods=['GET'])
def api_link_publico(rodeio_uuid):
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        rodeio = _row_to_dict(
            conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (rodeio_uuid,)).fetchone()
        )
        if not rodeio:
            return jsonify({'erro': 'Rodeio não encontrado'}), 404
        slug = _garantir_slug_rodeio(conn, rodeio)
        base = request.host_url.rstrip('/')
        return jsonify({
            'slug': slug,
            'url': f"{base}/inscricao/{slug}",
            'chave_pix': rodeio.get('chave_pix') or '000.000.000-00 (PIX FAKE DE TESTE)',
            'valor_vida_online': float(rodeio.get('valor_vida_online') if rodeio.get('valor_vida_online') is not None else 25.0),
            'limite_vidas_cpf': int(rodeio.get('limite_vidas_cpf') or 0),
            'link_pagamento_cartao': (rodeio.get('link_pagamento_cartao') or '').strip(),
        }), 200
    finally:
        conn.close()


@app.route('/api/inscricoes/<inscricao_uuid>/aprovar', methods=['PATCH'])
def api_aprovar_inscricao(inscricao_uuid):
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        insc = _row_to_dict(
            conn.execute('SELECT * FROM inscricoes WHERE uuid = ?', (inscricao_uuid,)).fetchone()
        )
        if not insc:
            return jsonify({'erro': 'Inscrição não encontrada'}), 404

        ts = now_iso()
        conn.execute(
            '''
            UPDATE inscricoes
            SET status_pagamento = 'pago', status_aprovacao = 'aprovado', updated_at = ?, synced = 0
            WHERE uuid = ?
            ''',
            (ts, inscricao_uuid)
        )
        existe = conn.execute(
            'SELECT id FROM mangueira_chamadas WHERE inscricao_uuid = ?',
            (inscricao_uuid,)
        ).fetchone()
        if not existe:
            conn.execute(
                '''
                INSERT INTO mangueira_chamadas (
                    uuid, rodeio_uuid, modalidade_uuid, inscricao_uuid,
                    fase, volta_numero, ordem_chamada, status_mangueira, updated_at, synced
                )
                VALUES (?, ?, ?, ?, 'classificatoria', 1, ?, 'aguardando', ?, 0)
                ''',
                (new_uuid(), insc['rodeio_uuid'], insc['modalidade_uuid'], inscricao_uuid, insc['numero_ordem'], ts)
            )
        conn.commit()
        return jsonify({'ok': True}), 200
    except Exception as exc:
        conn.rollback()
        return jsonify({'erro': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/rodeios/<rodeio_uuid>/relatorio-csv', methods=['GET'])
def api_relatorio_csv(rodeio_uuid):
    conn = get_db()
    try:
        _garantir_colunas_extras(conn)
        itens = _montar_inscricoes_enriquecidas(conn, rodeio_uuid)
        linhas = ['Ordem;Equipe/Lacador;CPF;Forca;Modalidade;Pagamento;Valor;Origem;Status Aprovacao;Acertos;Finalista']
        for i in itens:
            linhas.append(';'.join([
                str(i.get('numero_ordem', '')),
                (i.get('nome_equipe') or '').replace(';', ','),
                (i.get('cpf') or ''),
                i.get('forca', ''),
                (i.get('modalidade_nome') or '').replace(';', ','),
                i.get('status_pagamento', ''),
                f"{float(i.get('valor_pago') or 0):.2f}",
                i.get('origem') or 'comissao',
                i.get('status_aprovacao') or 'aprovado',
                str(i.get('acertos_classificatoria', 0)),
                'SIM' if i.get('classificado_final') else 'NAO',
            ]))
        csv_data = '\ufeff' + '\n'.join(linhas)
        return Response(
            csv_data,
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': f'attachment; filename=relatorio_rodeio_{rodeio_uuid[:8]}.csv'}
        )
    finally:
        conn.close()


if __name__ == '__main__':
    garantir_init_db()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)