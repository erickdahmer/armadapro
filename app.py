import os
import json
from functools import wraps
from flask import Flask, jsonify, request, render_template, session
from werkzeug.security import generate_password_hash, check_password_hash

from database import (
    get_db,
    init_db,
    is_postgres,
    now_iso,
    new_uuid,
)

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'armadapro-dev-secret-change-in-prod')

_db_inicializado = False


def _row_to_dict(row):
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {k: row[k] for k in row.keys()}


def _rows_to_list(rows):
    return [_row_to_dict(r) for r in rows]


def _garantir_coluna_cancha(conn):
    try:
        conn.execute("ALTER TABLE rodeios ADD COLUMN cancha TEXT DEFAULT ''")
        conn.commit()
    except Exception:
        conn.rollback()


def garantir_init_db(forcar=False):
    global _db_inicializado
    if _db_inicializado and not forcar:
        return
    init_db()
    conn = get_db()
    pg = is_postgres()
    bool_true = 'TRUE' if pg else '1'
    try:
        _garantir_coluna_cancha(conn)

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


def admin_obrigatorio(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('usuario_id'):
            return jsonify({'erro': 'Autenticação necessária'}), 401
        if session.get('usuario_perfil') != 'admin':
            return jsonify({'erro': 'Acesso restrito ao administrador'}), 403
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
        if request.method == 'GET':
            rows = conn.execute('SELECT * FROM rodeios ORDER BY id DESC').fetchall()
            return jsonify({'rodeios': _rows_to_list(rows)}), 200

        data = request.get_json(silent=True) or {}
        nome = (data.get('nome') or '').strip()
        if not nome:
            return jsonify({'erro': 'Nome do rodeio é obrigatório'}), 400

        _garantir_coluna_cancha(conn)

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

        try:
            conn.execute(
                '''
                INSERT INTO rodeios (
                    uuid, nome, tipo_rodeio, parque, cancha, cidade, uf,
                    data_inicio, data_fim, observacoes_regulamento, status, updated_at, synced
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                ''',
                (
                    uid,
                    nome,
                    tipo_rodeio,
                    parque,
                    cancha,
                    cidade,
                    uf,
                    data_inicio,
                    data_fim,
                    obs,
                    (data.get('status') or 'em_andamento').strip(),
                    ts,
                )
            )
        except Exception:
            conn.rollback()
            obs_com_cancha = f"Cancha: {cancha} | {obs}".strip(' |') if cancha else obs
            conn.execute(
                '''
                INSERT INTO rodeios (
                    uuid, nome, tipo_rodeio, parque, cidade, uf,
                    data_inicio, data_fim, observacoes_regulamento, status, updated_at, synced
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                ''',
                (
                    uid,
                    nome,
                    tipo_rodeio,
                    parque,
                    cidade,
                    uf,
                    data_inicio,
                    data_fim,
                    obs_com_cancha,
                    (data.get('status') or 'em_andamento').strip(),
                    ts,
                )
            )

        conn.commit()
        criado = _row_to_dict(conn.execute('SELECT * FROM rodeios WHERE uuid = ?', (uid,)).fetchone())
        return jsonify({'ok': True, 'rodeio': criado}), 201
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

        if request.method == 'GET':
            mods = _rows_to_list(
                conn.execute('SELECT * FROM modalidades WHERE rodeio_uuid = ? ORDER BY id ASC', (rodeio_uuid,)).fetchall()
            )
            for m in mods:
                forcas = _rows_to_list(
                    conn.execute(
                        'SELECT * FROM regras_forca WHERE modalidade_uuid = ? ORDER BY ordem_forca ASC, id ASC',
                        (m['uuid'],)
                    ).fetchall()
                )
                m['regras_forca'] = forcas
            return jsonify({'modalidades': mods}), 200

        data = request.get_json(silent=True) or {}
        nome = (data.get('nome') or '').strip()
        if not nome:
            return jsonify({'erro': 'Nome da modalidade é obrigatório'}), 400

        uid = new_uuid()
        ts = now_iso()
        integrantes = max(1, int(data.get('integrantes_por_equipe') or 2))
        valor = float(data.get('valor_inscricao') or 0)
        armadas_class = max(1, int(data.get('armadas_classificatoria') or 4))
        voltas_mata = max(0, int(data.get('voltas_mata_mata') or 2))
        desempate = (data.get('criterio_desempate') or 'armadas_seguidas').strip()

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

        for idx, f in enumerate(data.get('regras_forca') or [], start=1):
            nome_forca = (f.get('nome_forca') or '').strip()
            if not nome_forca:
                continue
            conn.execute(
                '''
                INSERT INTO regras_forca (
                    uuid, modalidade_uuid, nome_forca, ordem_forca,
                    armadas_min, armadas_max, voltas_mata_mata, premiacao_descricao, updated_at, synced
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                ''',
                (
                    new_uuid(),
                    uid,
                    nome_forca,
                    int(f.get('ordem_forca') or idx),
                    int(f.get('armadas_min') or 0),
                    int(f.get('armadas_max') or armadas_class),
                    int(f['voltas_mata_mata']) if f.get('voltas_mata_mata') is not None else voltas_mata,
                    (f.get('premiacao_descricao') or '').strip(),
                    ts,
                )
            )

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


@app.route('/api/modalidades/<modalidade_uuid>/forcas', methods=['POST'])
def api_adicionar_forca(modalidade_uuid):
    conn = get_db()
    try:
        mod = _row_to_dict(conn.execute('SELECT * FROM modalidades WHERE uuid = ?', (modalidade_uuid,)).fetchone())
        if not mod:
            return jsonify({'erro': 'Modalidade não encontrada'}), 404

        data = request.get_json(silent=True) or {}
        nome_forca = (data.get('nome_forca') or '').strip()
        if not nome_forca:
            return jsonify({'erro': 'Nome da força é obrigatório'}), 400

        uid = new_uuid()
        ts = now_iso()
        armadas_min = int(data.get('armadas_min') if data.get('armadas_min') is not None else 1)
        armadas_max = int(data.get('armadas_max') if data.get('armadas_max') is not None else mod['armadas_classificatoria'])
        voltas_mata = (
            int(data['voltas_mata_mata'])
            if data.get('voltas_mata_mata') not in (None, '')
            else mod['voltas_mata_mata']
        )

        conn.execute(
            '''
            INSERT INTO regras_forca (
                uuid, modalidade_uuid, nome_forca, ordem_forca,
                armadas_min, armadas_max, voltas_mata_mata, premiacao_descricao, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            ''',
            (
                uid,
                modalidade_uuid,
                nome_forca,
                int(data.get('ordem_forca') or 1),
                armadas_min,
                armadas_max,
                voltas_mata,
                (data.get('premiacao_descricao') or '').strip(),
                ts,
            )
        )
        conn.commit()
        forca = _row_to_dict(conn.execute('SELECT * FROM regras_forca WHERE uuid = ?', (uid,)).fetchone())
        return jsonify({'ok': True, 'forca': forca}), 201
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

        if request.method == 'GET':
            modalidade_uuid = (request.args.get('modalidade_uuid') or '').strip()
            if modalidade_uuid:
                rows = conn.execute(
                    '''
                    SELECT i.*, m.nome AS modalidade_nome, m.valor_inscricao
                    FROM inscricoes i
                    JOIN modalidades m ON m.uuid = i.modalidade_uuid
                    WHERE i.rodeio_uuid = ? AND i.modalidade_uuid = ?
                    ORDER BY i.numero_ordem ASC, i.id ASC
                    ''',
                    (rodeio_uuid, modalidade_uuid)
                ).fetchall()
            else:
                rows = conn.execute(
                    '''
                    SELECT i.*, m.nome AS modalidade_nome, m.valor_inscricao
                    FROM inscricoes i
                    JOIN modalidades m ON m.uuid = i.modalidade_uuid
                    WHERE i.rodeio_uuid = ?
                    ORDER BY m.id ASC, i.numero_ordem ASC, i.id ASC
                    ''',
                    (rodeio_uuid,)
                ).fetchall()

            lista = []
            for r in rows:
                item = _row_to_dict(r)
                try:
                    item['integrantes'] = json.loads(item.get('integrantes_json') or '[]')
                except Exception:
                    item['integrantes'] = []
                lista.append(item)
            return jsonify({'inscricoes': lista}), 200

        data = request.get_json(silent=True) or {}
        modalidade_uuid = (data.get('modalidade_uuid') or '').strip()
        if not modalidade_uuid:
            return jsonify({'erro': 'Selecione a modalidade'}), 400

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
                uuid, rodeio_uuid, modalidade_uuid, numero_ordem, nome_equipe,
                integrantes_json, valor_pago, status_pagamento, forma_pagamento,
                status_competicao, updated_at, synced
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'inscrito', ?, 0)
            ''',
            (
                insc_uid,
                rodeio_uuid,
                modalidade_uuid,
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
        criada['integrantes'] = integrantes
        return jsonify({'ok': True, 'inscricao': criada}), 201
    except Exception as exc:
        conn.rollback()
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
        for tbl in ('rodeios', 'modalidades', 'regras_forca', 'competidores', 'inscricoes', 'mangueira_chamadas', 'armadas'):
            row = conn.execute(f'SELECT COUNT(*) AS total FROM {tbl} WHERE synced = 0').fetchone()
            pendentes[tbl] = _row_to_dict(row)['total']
        ultimo_log = _row_to_dict(conn.execute('SELECT * FROM sync_log ORDER BY id DESC LIMIT 1').fetchone())
        return jsonify({
            'engine': 'postgresql' if is_postgres() else 'sqlite_local',
            'pendentes_sync': pendentes,
            'total_pendentes': sum(pendentes.values()),
            'ultimo_sync': ultimo_log,
        }), 200
    finally:
        conn.close()


if __name__ == '__main__':
    garantir_init_db()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)