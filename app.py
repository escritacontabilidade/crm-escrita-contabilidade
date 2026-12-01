import streamlit as st
import pandas as pd
import os

from database import (
    get_supabase,
    fetch_table,
    insert_data,
    upsert_data,
    get_config_val,
    get_origem_perguntas,
    get_perguntas_por_origem,
)
from servicos_especificos import formulario_servico, proposta_manual, TIPOS, tabela_respostas, limpar_json
from pricing import calcular_preco_completo, calcular_custo_hora_real
from validators import (
    validar_campos_basicos_cliente,
    validar_formulario_lead,
    validar_pergunta_segmento,
)
from pdf_builder import gerar_pdf, gerar_pdf_proposta_comercial
from utils import (
    formatar_moeda,
    formatar_numero_br,
    converter_numero_br,
    limpar_nome_arquivo,
    get_drive_service,
    upload_arquivo_para_drive,
    upload_pdf_proposta_para_drive
)
import io
import re
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
import fitz
from openpyxl import load_workbook
from proposal_builder_v2 import gerar_pdf_proposta_comercial_v2
from proposal_html_builder import gerar_pdf_proposta_html
from email_sender import enviar_email_proposta
from radar_module import tela_radar, tela_cliente_radar
from export_precificacao import tela_exportar_matriz_precificacao
from grupos_module import tela_grupos_economicos
from analista_ia import tela_analista_ia
from admin_precificacao import tela_admin_precificacao
from dashboard_leads import renderizar_dashboard_leads
from dashboard_comercial import tela_dashboard_comercial
from pipeline_comercial import tela_pipeline_comercial
from auditoria_comercial import tela_auditoria_comercial
from analise_balancete import tela_analise_balancete
from filiais_module import (
    eh_pergunta_filial,
    renderizar_detalhes_filiais,
    CHAVE_DETALHAMENTO_FILIAIS,
)
from constituicao_module import renderizar_formulario_constituicao
from theme_escrita import aplicar_tema_escrita
from ui_escrita import cabecalho_pagina, badge_status
from monitoramento_producao_integrado import tela_monitoramento_producao

def email_valido(email):
    """
    Valida a estrutura básica de um endereço de e-mail.
    Exemplos aceitos:
    nome@empresa.com
    nome@empresa.com.br
    nome.sobrenome@empresa.com.br
    financeiro@empresa.contabil.br
    """
    if not email:
        return False

    email = str(email).strip()

    padrao = r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"

    return re.fullmatch(padrao, email) is not None


def telefone_valido(telefone):
    """
    Valida telefone brasileiro com DDD.
    Aceita telefone fixo ou celular, com ou sem formatação.

    Exemplos:
    (41) 3333-4444
    (41) 99999-9999
    4133334444
    41999999999
    +55 41 99999-9999
    """
    if not telefone:
        return False

    numeros = re.sub(r"\D", "", str(telefone))

    # Remove código do Brasil quando informado
    if numeros.startswith("55") and len(numeros) in (12, 13):
        numeros = numeros[2:]

    # DDD + 8 dígitos (fixo) ou DDD + 9 dígitos (celular)
    if len(numeros) not in (10, 11):
        return False

    ddd = numeros[:2]
    numero = numeros[2:]

    # DDD não pode começar com zero
    if ddd[0] == "0":
        return False

    # Evita números evidentemente inválidos
    if len(set(numeros)) == 1:
        return False

    # Celular brasileiro deve começar com 9
    if len(numero) == 9 and not numero.startswith("9"):
        return False

    # Telefone fixo normalmente começa entre 2 e 5
    if len(numero) == 8 and numero[0] not in "2345":
        return False

    return True

def autenticar_usuario(usuario, senha):
    try:
        for perfil, dados in st.secrets["auth"].items():
            if usuario == dados["username"] and senha == dados["password"]:
                return perfil
        return None
    except Exception:
        return None


def tela_login():
    st.title("🔐 Acesso Interno")
    st.write("Informe usuário e senha para acessar a área interna do CRM.")

    usuario = st.text_input("Usuário")
    senha = st.text_input("Senha", type="password")

    if st.button("Entrar"):
        perfil = autenticar_usuario(usuario, senha)

        if perfil:
            st.session_state["autenticado"] = True
            st.session_state["perfil_usuario"] = perfil
            st.success("Login realizado com sucesso.")
            st.rerun()
        else:
            st.error("Usuário ou senha inválidos.")

def estilo_status_linha(row):
    status = str(row.get("status_comercial", "")).strip()

    if status == "Em aberto":
        cor = "background-color: #fff3cd; color: #000000;"
    elif status == "Preço apresentado":
        cor = "background-color: #cfe2ff; color: #000000;"
    elif status == "Contrato fechado":
        cor = "background-color: #d1e7dd; color: #000000;"
    elif status == "Negativa":
        cor = "background-color: #f8d7da; color: #000000;"
    elif status == "Sem resposta":
        cor = "background-color: #e2e3e5; color: #000000;"
    else:
        cor = ""

    return [cor] * len(row)

        
def normalizar_regime_para_tabela(regime):
    if not regime:
        return ""

    regime = str(regime).strip()

    mapa = {
        "Simples": "Simples",
        "Simples Nacional": "Simples",

        "Presumido": "Lucro Presumido",
        "Lucro Presumido": "Lucro Presumido",

        "Lucro Real Trimestral": "Lucro Real Trimestral",
        "Lucro Real Anual": "Lucro Real Anual",

        "Não sei": "Simples",
    }

    return mapa.get(regime, regime)


def buscar_tabela_base(segmento):
    try:
        res = supabase.table("mapa_segmento_precificacao") \
            .select("tabela_base") \
            .eq("segmento_questionario", segmento) \
            .eq("ativo", True) \
            .limit(1) \
            .execute()

        if res.data:
            return res.data[0]["tabela_base"]
    except Exception as e:
        st.error(f"Erro ao buscar tabela base: {e}")

    return None


def buscar_preco_base_inicial(tabela_base, regime, faturamento):
    try:
        faturamento = float(faturamento or 0)
        regime_tabela = normalizar_regime_para_tabela(regime)

        res = supabase.table("precos_base_precificacao") \
            .select("*") \
            .eq("tabela_base", tabela_base) \
            .eq("regime", regime_tabela) \
            .eq("ativo", True) \
            .order("faixa_inicial") \
            .execute()

        if not res.data:
            return 0.0, None

        for linha in res.data:
            faixa_inicial = float(linha.get("faixa_inicial") or 0)
            faixa_final = float(linha.get("faixa_final") or 0)
            sem_limite_superior = bool(linha.get("sem_limite_superior"))
            valor_base = float(linha.get("valor_base") or 0)

            if sem_limite_superior:
                if faturamento >= faixa_inicial:
                    return valor_base, linha
            else:
                if faixa_inicial <= faturamento <= faixa_final:
                    return valor_base, linha

    except Exception as e:
        st.error(f"Erro ao buscar preço base inicial: {e}")

    return 0.0, None


def buscar_regras_precificacao(segmento_origem):
    try:
        res = supabase.table("regras_perguntas_precificacao") \
            .select("*") \
            .eq("segmento_origem", segmento_origem) \
            .eq("ativo", True) \
            .execute()

        return res.data if res.data else []
    except Exception as e:
        st.error(f"Erro ao buscar regras de precificação: {e}")
        return []

def arquivo_parece_balancete(uploaded_file):
    if not hasattr(uploaded_file, "name"):
        return False, "Nenhum arquivo válido foi enviado."

    nome = str(uploaded_file.name or "").lower()
    tipo = str(uploaded_file.type or "").lower()

    palavras_chave = [
        "balancete",
        "conta",
        "saldo",
        "saldo anterior",
        "saldo atual",
        "débito",
        "debito",
        "crédito",
        "credito",
        "ativo",
        "passivo",
        "receita",
        "despesa",
        "resultado",
    ]

    texto = ""

    try:
        if nome.endswith(".pdf") or "pdf" in tipo:
            pdf_bytes = uploaded_file.getvalue()
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")

            for page in doc:
                texto += page.get_text("text") + "\n"

        elif nome.endswith(".xlsx") or nome.endswith(".xlsm"):
            arquivo = io.BytesIO(uploaded_file.getvalue())
            wb = load_workbook(arquivo, data_only=True, read_only=True)

            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    texto += " ".join([str(c) for c in row if c is not None]) + "\n"

        else:
            return False, "Formato não aceito. Envie PDF ou Excel."

        texto_lower = texto.lower()
        encontrados = [p for p in palavras_chave if p in texto_lower]
        
        obrigatorias = ["saldo", "conta"]
        
        if not all(p in texto_lower for p in obrigatorias):
            return False, "Arquivo não possui estrutura mínima de balancete. Precisa conter termos como saldo e conta."
        
        if len(encontrados) >= 5:
            return True, f"Arquivo validado como possível balancete. Termos encontrados: {', '.join(encontrados[:5])}"
        
        return False, "O arquivo não parece ser um balancete contábil. Verifique se enviou o documento correto."

    except Exception as e:
        return False, f"Não foi possível validar o arquivo: {e}"


# --- 1. CONFIGURAÇÃO DA PÁGINA ---
st.set_page_config(page_title="CRM & Precificação Escrita", layout="wide", page_icon="📄")
aplicar_tema_escrita()

try:
    supabase = get_supabase()
except Exception as e:
    st.error(f"Erro de conexão com o Supabase: {e}")
    st.stop()

def tela_lead_site():
    st.image("Logo Escrita.png", width=200)
    st.title("Fale com a Escrita Contabilidade")

    with st.form("form_site"):
        ajuda = st.text_area("Em que podemos ajudar? *", placeholder="Estou entrando em contato pois preciso...")
        nome = st.text_input("Nome Completo *")

        col1, col2 = st.columns(2)
        with col1:
            email = st.text_input("E-mail *")
        with col2:
            telefone = st.text_input("Telefone")

        possui_empresa = st.selectbox(
            "Você já possui uma empresa constituída? *",
            ["", "Sim", "Não"]
        )

        nome_empresa = st.text_input("Nome da Empresa")

        col3, col4 = st.columns(2)
        with col3:
            cnpj = st.text_input("CNPJ")
        with col4:
            cidade = st.text_input("Cidade")

        col5, col6, col7 = st.columns(3)
        with col5:
            uf = st.text_input("UF")
        with col6:
            faturamento_anual_txt = st.text_input(
                "Faturamento Anual",
                value="0,00",
                placeholder="Ex: 1.000.000,00"
            )
            
            faturamento_anual = converter_numero_br(faturamento_anual_txt)
        with col7:
            forma_tributacao = st.selectbox(
                "Forma de Tributação",
                [
                    "",
                    "Simples Nacional",
                    "Lucro Presumido",
                    "Lucro Real Trimestral",
                    "Lucro Real Anual",
                    "MEI",
                    "Não sei",
                ]
            )

        detalhes_empresa = st.text_area("Detalhes sobre a empresa")

        enviar = st.form_submit_button("Enviar")

        if enviar:
            if not ajuda or not nome or not email or not possui_empresa:
                st.warning("Preencha os campos obrigatórios marcados com *.")
                st.stop()

            obj = {
                "tipo_lead": "site",
                "origem": "formulario_site",
                "status": "Novo",
                "nome_empresa": nome_empresa,
                "responsavel": nome,
                "whatsapp": telefone,
                "email": email,
                "telefone": telefone,
                "possui_empresa_constituida": possui_empresa,
                "cnpj": cnpj,
                "cidade": cidade,
                "uf": uf,
                "faturamento_medio": faturamento_anual,
                "forma_tributacao": forma_tributacao,
                "descricao_atividades": ajuda,
                "detalhes_empresa": detalhes_empresa,
                "segmento": "Não informado",
                "regime": forma_tributacao,
                "respostas_segmento": {
                    "Em que podemos ajudar?": ajuda,
                    "Você já possui uma empresa constituída?": possui_empresa,
                    "Detalhes sobre a empresa": detalhes_empresa
                },
                "ativo": True
            }

            try:
                supabase.table("leads_externos").insert(obj).execute()
                st.success("Recebemos sua solicitação. Em breve entraremos em contato.")
                st.stop()
            except Exception as e:
                st.error(f"Erro ao salvar lead do site: {e}")
                
# --- 5. LÓGICA DE ACESSO (CLIENTE VS CONTADOR) ---
query_params = st.query_params
is_cliente = query_params.get("modo") == "cliente"
is_site = query_params.get("modo") == "site"
is_cliente_radar = query_params.get("modo") == "cliente_radar"
is_constituicao = query_params.get("modo") == "constituicao"

# Correção exclusiva do formulário externo para celulares em modo escuro.
if is_cliente:
    st.markdown("""
    <style>
    html, body, .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"],
    [data-testid="stMainBlockContainer"],
    .block-container {
        background-color: #FFFFFF !important;
        color: #0D2F4F !important;
        color-scheme: light !important;
    }

    [data-testid="stAppViewContainer"] h1,
    [data-testid="stAppViewContainer"] h2,
    [data-testid="stAppViewContainer"] h3,
    [data-testid="stAppViewContainer"] p,
    [data-testid="stAppViewContainer"] label,
    [data-testid="stAppViewContainer"] [data-testid="stWidgetLabel"],
    [data-testid="stAppViewContainer"] [data-testid="stWidgetLabel"] p {
        color: #0D2F4F !important;
    }

    [data-testid="stAppViewContainer"] input,
    [data-testid="stAppViewContainer"] textarea,
    [data-testid="stAppViewContainer"] [data-baseweb="input"],
    [data-testid="stAppViewContainer"] [data-baseweb="input"] > div,
    [data-testid="stAppViewContainer"] [data-baseweb="textarea"],
    [data-testid="stAppViewContainer"] [data-baseweb="textarea"] > div {
        background-color: #FFFFFF !important;
        color: #111827 !important;
        -webkit-text-fill-color: #111827 !important;
        caret-color: #111827 !important;
    }

    [data-testid="stAppViewContainer"] input::placeholder,
    [data-testid="stAppViewContainer"] textarea::placeholder {
        color: #6B7280 !important;
        -webkit-text-fill-color: #6B7280 !important;
        opacity: 1 !important;
    }

    [data-testid="stAppViewContainer"] [data-baseweb="select"] > div {
        background-color: #FFFFFF !important;
        color: #111827 !important;
    }

    [data-testid="stAppViewContainer"] [data-baseweb="select"] span,
    [data-testid="stAppViewContainer"] [data-baseweb="select"] div,
    [data-testid="stAppViewContainer"] [role="radiogroup"] *,
    [data-testid="stAppViewContainer"] [data-testid="stFileUploader"] * {
        color: #111827 !important;
    }

    [data-testid="stAppViewContainer"] [data-baseweb="select"] svg {
        fill: #111827 !important;
        color: #111827 !important;
    }

    [data-testid="stAppViewContainer"] [data-testid="stFileUploaderDropzone"] {
        background-color: #F8FAFC !important;
        color: #111827 !important;
    }

    [data-testid="stAppViewContainer"] hr {
        border-color: #D7DEE7 !important;
    }

    [data-testid="stAppViewContainer"] .stButton > button,
    [data-testid="stAppViewContainer"] .stFormSubmitButton > button {
        background-color: #0D2F4F !important;
        color: #FFFFFF !important;
        border-color: #0D2F4F !important;
    }

    [data-testid="stAppViewContainer"] .stButton > button *,
    [data-testid="stAppViewContainer"] .stFormSubmitButton > button * {
        color: #FFFFFF !important;
    }

    @media (prefers-color-scheme: dark) {
        html, body, .stApp,
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        [data-testid="stMainBlockContainer"],
        .block-container {
            background-color: #FFFFFF !important;
            color: #0D2F4F !important;
            color-scheme: light !important;
        }

        [data-testid="stAppViewContainer"] input,
        [data-testid="stAppViewContainer"] textarea,
        [data-testid="stAppViewContainer"] [data-baseweb="input"],
        [data-testid="stAppViewContainer"] [data-baseweb="textarea"],
        [data-testid="stAppViewContainer"] [data-baseweb="select"] > div {
            background-color: #FFFFFF !important;
            color: #111827 !important;
            -webkit-text-fill-color: #111827 !important;
        }
    }
    </style>
    """, unsafe_allow_html=True)
if query_params.get("modo") in ("fiscal", "folha"):
    formulario_servico(supabase, "Fiscal" if query_params.get("modo") == "fiscal" else "Folha de Pagamento")
    st.stop()

if is_constituicao:
    renderizar_formulario_constituicao()
    st.stop()

if is_site:
    tela_lead_site()
    st.stop()

if is_cliente_radar:
    token = query_params.get("token")

    if not token:
        st.error("Link inválido. Token não informado.")
        st.stop()

    tela_cliente_radar(supabase, token)
    st.stop()

if "autenticado" not in st.session_state:
    st.session_state["autenticado"] = False



if is_cliente:
    st.image("Logo Escrita.png", width=200)
    st.title("📝 Solicitação de Orçamento")
    st.write("Preencha os dados abaixo para receber nossa proposta comercial.")

    # 1. Busca os segmentos
    res_seg = supabase.table("segmentos").select("nome").execute()
    lista_segmentos = [s["nome"] for s in res_seg.data] if res_seg.data else []

    # 2. Cliente escolhe um ou mais segmentos
    res_regras = supabase.table("regras_segmento").select("segmentos").execute()
    lista_segmentos = [r["segmentos"] for r in res_regras.data] if res_regras.data else []
    
    f_segmento = st.selectbox(
        "Selecione o segmento da empresa",
        lista_segmentos
    )
    # 3. Busca perguntas pela origem correta
    res_perg_data = []

    if f_segmento:
        try:
            origem_perguntas = get_origem_perguntas(f_segmento)
    
            res_perg_data = get_perguntas_por_origem(origem_perguntas)
    
            # Regra específica:
            # Agente de Carga utiliza a base de perguntas de Prestadoras de Serviço,
            # porém não deve receber a pergunta de alocação de mão de obra por CNO.
            if str(f_segmento).strip().lower() == "agente de carga":
                res_perg_data = [
                    p for p in res_perg_data
                    if "alocação de mão de obra por cno"
                    not in str(p.get("pergunta", "")).strip().lower()
                ]
    
        except Exception as e:
            st.error(f"Erro ao carregar perguntas do segmento: {e}")

    with st.form("form_externo"):
        f_empresa = st.text_input("Nome da Empresa")
        f_cnpj = st.text_input("CNPJ")
        f_resp = st.text_input("Seu Nome")
        
        st.markdown("**Contato**")
        st.caption("Informe pelo menos um dos dois: WhatsApp ou E-mail.")
        
        col_contato1, col_contato2 = st.columns(2)
        
        with col_contato1:
            f_whatsapp = st.text_input(
                "WhatsApp (com DDD)",
                placeholder="Ex: (41) 99999-9999"
            )
        
        with col_contato2:
            f_email = st.text_input(
                "E-mail",
                placeholder="Ex: contato@empresa.com.br"
            )
        
        f_regime = st.selectbox(
            "Regime Atual",
            [
                "Simples",
                "Presumido",
                "Lucro Real Trimestral",
                "Lucro Real Anual",
                "Não sei",
            ]
        )
    
        st.divider()
        st.subheader("Informações Gerais")
    
        faturamento_medio_txt = st.text_input(
            "Faturamento médio mensal (R$)",
            value="0,00",
            placeholder="Ex: 1.000.000,00",
            key="cli_faturamento_txt"
        )
        
        faturamento_medio = converter_numero_br(faturamento_medio_txt)
        
        descricao_atividades = st.text_area(
            "Breve descrição sobre as atividades exercidas pela empresa",
            value="",
            key="cli_descricao"
        )
    
        respostas_extras = {}
        if res_perg_data:
            st.divider()
            st.subheader("Informações Adicionais")
    
            for p in res_perg_data:
                st.markdown(f"**{p['pergunta']}**")

                if "Múltipla Escolha" in p["tipo_campo"]:
                    ops = [o.strip() for o in str(p["opcoes"]).split(",") if o.strip()]
                    respostas_extras[p["pergunta"]] = st.radio(
                        "Selecione uma opção:",
                        ops,
                        key=f"ext_{p['id']}"
                    )
                elif p["tipo_campo"] == "Texto Livre":
                    pergunta_texto = str(p["pergunta"]).strip().lower()
                
                    if "enviar o último balancete" in pergunta_texto or "enviar o ultimo balancete" in pergunta_texto:
                        respostas_extras[p["pergunta"]] = st.file_uploader(
                            "Anexe o balancete",
                            type=["pdf", "xlsx", "xlsm"],
                            key=f"ext_balancete_{p['id']}"
                        )
                    else:
                        respostas_extras[p["pergunta"]] = st.text_area(
                            "Digite sua resposta:",
                            key=f"ext_{p['id']}"
                        )
                else:
                    respostas_extras[p["pergunta"]] = st.number_input(
                        "Informe a quantidade:",
                        min_value=0,
                        step=1,
                        key=f"ext_{p['id']}"
                    )

                st.write("")

        if st.form_submit_button("Enviar Solicitação"):

            # =====================================================
            # VALIDAÇÕES DO FORMULÁRIO EXTERNO
            # =====================================================
        
            erros = validar_formulario_lead(
                f_empresa,
                f_resp,
                f_whatsapp,
                f_segmento
            )
        
            whatsapp_informado = str(f_whatsapp or "").strip()
            email_informado = str(f_email or "").strip()
        
            # É obrigatório informar pelo menos um meio de contato
            if not whatsapp_informado and not email_informado:
                erros.append(
                    "Informe pelo menos um meio de contato: WhatsApp ou E-mail."
                )
        
            # Se informou WhatsApp, precisa ser válido
            if whatsapp_informado and not telefone_valido(whatsapp_informado):
                erros.append(
                    "O WhatsApp informado não é válido. "
                    "Informe o DDD e o número. Exemplo: (41) 99999-9999."
                )
        
            # Se informou e-mail, precisa ser válido
            if email_informado and not email_valido(email_informado):
                erros.append(
                    "O e-mail informado não é válido. "
                    "Exemplo: contato@empresa.com.br."
                )
        
            if erros:
                for erro in erros:
                    st.warning(erro)
        
            else:
                try:
                    obj = {
                        "nome_empresa": f_empresa,
                        "cnpj": f_cnpj,
                        "responsavel": f_resp,
                        "whatsapp": whatsapp_informado,
                        "telefone": whatsapp_informado,
                        "email": email_informado,
                        "regime": f_regime,
                        "segmento": f_segmento,
                        "faturamento_medio": faturamento_medio,
                        "descricao_atividades": descricao_atividades,
                        "respostas_segmento": {
                            k: (v.name if hasattr(v, "name") else v)
                            for k, v in respostas_extras.items()
                        }
                    }
        
                    cnpj_limpo = "".join([c for c in str(f_cnpj or "") if c.isdigit()])

                    if cnpj_limpo:
                        obj["cnpj"] = cnpj_limpo
                    
                        res_existente = supabase.table("leads_externos") \
                            .select("*") \
                            .eq("cnpj", cnpj_limpo) \
                            .eq("tipo_servico", "Contabilidade") \
                            .eq("ativo", True) \
                            .limit(1) \
                            .execute()
                    
                        if res_existente.data:
                            lead_id_existente = res_existente.data[0]["id"]
                    
                            res_insert = supabase.table("leads_externos") \
                                .update(obj) \
                                .eq("id", lead_id_existente) \
                                .execute()
                        else:
                            res_insert = supabase.table("leads_externos").insert(obj).execute()
                    else:
                        res_insert = supabase.table("leads_externos").insert(obj).execute()
        
                    if not res_insert.data:
                        st.error("Não foi possível salvar o lead.")
                        st.stop()
        
                    lead_salvo = res_insert.data[0]
                    lead_id = lead_salvo["id"]
        
                    for pergunta, valor in respostas_extras.items():
                        pergunta_texto = str(pergunta).strip().lower()
        
                        if "balancete" in pergunta_texto and hasattr(valor, "name"):
                            arquivo_ok, mensagem_validacao = arquivo_parece_balancete(valor)

                            if not arquivo_ok:
                                st.error(mensagem_validacao)
                                st.stop()
                                
                            pasta_drive_id = st.secrets["drive_balancetes_folder_id"]
        
                            arquivo_info = upload_arquivo_para_drive(
                                uploaded_file=valor,
                                nome_empresa=f_empresa,
                                lead_id=lead_id,
                                pasta_drive_id=pasta_drive_id
                            )
        
                            supabase.table("lead_arquivos").insert({
                                "lead_id": lead_id,
                                "tipo_arquivo": "balancete",
                                "nome_original": arquivo_info["nome_original"],
                                "nome_salvo": arquivo_info["nome_salvo"],
                                "drive_file_id": arquivo_info["drive_file_id"],
                                "drive_link": arquivo_info["drive_link"],
                                "mime_type": arquivo_info["mime_type"]
                            }).execute()
        
                    st.success("✅ Recebemos seus dados e o balancete foi anexado com sucesso.")
                    st.stop()
        
                except Exception as e:
                    st.error(f"Erro ao salvar lead/anexar balancete: {e}")
else:
    if not st.session_state["autenticado"]:
        tela_login()
        st.stop()
        
    if os.path.exists("Logo Escrita.png"):
        st.sidebar.image("Logo Escrita.png", width=200)

    if st.sidebar.button("Sair"):
        st.session_state["autenticado"] = False
        st.session_state["perfil_usuario"] = ""
        st.rerun()
        
    perfil_usuario = st.session_state.get("perfil_usuario", "")

    menus_permitidos = [
        "Leads Recebidos",
        "Leads Arquivados",
        "Nova Proposta",
        "Proposta Comercial",
        "Dashboard Comercial",
        "Análise do Balancete",
        "Orçamentos",
        "Propostas Arquivadas",
        "Monitoramento de Produção",
        "Radar",
        "Grupos Econômicos",
        "Matriz de Precificação",
        "Administração da Precificação",
        "Pipeline Comercial",
        "Auditoria Comercial",
        "Analista IA",
        "Link para Cliente"
    ]
    
    if perfil_usuario == "admin":
        menus_permitidos.append("Configurações")
    
    if "menu_principal" not in st.session_state:
        st.session_state["menu_principal"] = "Leads Recebidos"
    
    # Se alguma tela solicitou mudança de menu,
    # aplica antes de criar o selectbox.
    if "proximo_menu" in st.session_state:
        st.session_state["menu_principal"] = st.session_state.pop(
            "proximo_menu"
        )
    
    menu = st.sidebar.selectbox(
        "Navegação",
        menus_permitidos,
        key="menu_principal"
    )

    if menu == "Leads Recebidos":
        st.title("📥 Leads Recebidos")
    
        renderizar_dashboard_leads(supabase)

        try:
            res_leads = supabase.table("leads_externos") \
                .select("*") \
                .eq("ativo", True) \
                .order("created_at", desc=True) \
                .execute()

            if res_leads.data:
                df_leads = pd.DataFrame(res_leads.data)
                df_leads["tipo_servico"] = df_leads["tipo_servico"].fillna("Contabilidade")
                filtro_servico = st.selectbox("Tipo de serviço", ["Todos", "Contabilidade", *TIPOS], key="leads_tipo_servico")
                if filtro_servico != "Todos":
                    df_leads = df_leads[df_leads["tipo_servico"] == filtro_servico]
                if df_leads.empty:
                    st.info("Nenhum lead neste filtro.")
                    st.stop()

                colunas_exibir = [
                    "id",
                    "nome_empresa",
                    "tipo_servico",
                    "responsavel",
                    "tipo_unidade_cliente",
                    "tipo_unidade",
                    "grupo_economico",
                    "grupo_economico_id",
                    "empresa_principal",
                    "segmento",
                    "regime",
                    "status",
                    "created_at"
                ]
                colunas_exibir = [c for c in colunas_exibir if c in df_leads.columns]

                st.dataframe(df_leads[colunas_exibir], use_container_width=True)

                lista_opcoes = [
                    f"{row['id']} | {row.get('nome_empresa', '')} | {row.get('segmento', '')}"
                    for _, row in df_leads.iterrows()
                ]

                lead_escolhido = st.selectbox(
                    "Selecione um lead para analisar",
                    lista_opcoes
                )

                lead_id = int(lead_escolhido.split("|")[0].strip())
                lead_data = df_leads[df_leads["id"] == lead_id].iloc[0].to_dict()

                if lead_data.get("tipo_servico") in TIPOS:
                    st.subheader("Respostas do serviço solicitado")
                    st.write(limpar_json(lead_data.get("descricao_atividades")) or "")
                    st.dataframe(tabela_respostas(lead_data.get("respostas_segmento")), hide_index=True, use_container_width=True)
                st.divider()
                st.subheader("Validação Comercial do Lead")

                c1, c2, c3 = st.columns(3)
                c1.info(f"Empresa: {lead_data.get('nome_empresa', '')}")
                c2.info(f"Cliente informou: {lead_data.get('tipo_unidade_cliente') or 'Não informado'}")
                c3.info(f"Validação atual: {lead_data.get('tipo_unidade') or 'Não definido'}")

                res_grupos = supabase.table("grupos_economicos") \
                    .select("*") \
                    .eq("ativo", True) \
                    .order("nome_grupo") \
                    .execute()

                grupos = res_grupos.data or []

                opcoes_grupo = ["Sem grupo"] + [
                    f"{g['id']} | {g.get('nome_grupo', '')}"
                    for g in grupos
                ]

                grupo_atual_id = lead_data.get("grupo_economico_id")
                index_grupo = 0

                if grupo_atual_id:
                    for idx, opcao in enumerate(opcoes_grupo):
                        if opcao.startswith(f"{grupo_atual_id} |"):
                            index_grupo = idx
                            break

                tipo_atual = lead_data.get("tipo_unidade")
                opcoes_tipo = ["Não definido", "Matriz", "Filial"]

                if tipo_atual not in opcoes_tipo:
                    tipo_atual = "Não definido"

                with st.form("form_validacao_lead"):
                    tipo_validado = st.selectbox(
                        "Tipo validado pela Escrita",
                        opcoes_tipo,
                        index=opcoes_tipo.index(tipo_atual)
                    )

                    grupo_escolhido = st.selectbox(
                        "Grupo econômico",
                        opcoes_grupo,
                        index=index_grupo
                    )

                    empresa_principal = st.checkbox(
                        "Empresa principal do grupo",
                        value=bool(lead_data.get("empresa_principal"))
                    )

                    salvar_validacao = st.form_submit_button("Salvar validação comercial")

                    if salvar_validacao:
                        grupo_id = None
                        grupo_nome = None

                        if grupo_escolhido != "Sem grupo":
                            grupo_id = int(grupo_escolhido.split("|")[0].strip())
                            grupo_nome = grupo_escolhido.split("|", 1)[1].strip()

                        dados_update = {
                            "tipo_unidade": None if tipo_validado == "Não definido" else tipo_validado,
                            "grupo_economico_id": grupo_id,
                            "grupo_economico": grupo_nome,
                            "empresa_principal": empresa_principal,
                            "updated_at": pd.Timestamp.now().isoformat()
                        }

                        supabase.table("leads_externos").update(dados_update).eq("id", lead_id).execute()

                        st.success("Validação comercial salva com sucesso.")
                        st.rerun()

                st.divider()

                col_btn1, col_btn2, col_btn3 = st.columns(3)

                with col_btn1:
                    if st.button("Gerar proposta manual" if lead_data.get("tipo_servico") in TIPOS else "Carregar para Precificação"):

                        # Inicia uma proposta independente para o lead selecionado.
                        # Impede a reutilização do orçamento de outro cliente.
                        st.session_state["proposta_em_edicao"] = False
                        st.session_state.pop("orcamento_atual_id", None)
                        st.session_state.pop("proposta_atual", None)
                    
                        # Limpa dados de PDFs gerados anteriormente.
                        st.session_state.pop("pdf_proposta_path", None)
                        st.session_state.pop("pdf_proposta_versao", None)
                    
                        # Limpa os campos utilizados na proposta anterior.
                        for chave in list(st.session_state.keys()):
                            if (
                                chave.startswith("np_")
                                or chave.startswith("p_")
                                or chave == "cli_descricao"
                                or chave == "valor_final_proposta_txt"
                            ):
                                del st.session_state[chave]
                    
                        st.session_state["lead_em_analise"] = lead_data
                        st.session_state["lead_balancete"] = lead_data

                        try:
                            supabase.table("leads_externos").update({
                                "status": "Em análise"
                            }).eq("id", lead_id).execute()
                        except Exception as e:
                            st.warning(f"Não foi possível atualizar o status do lead: {e}")

                        st.success("Lead carregado. Agora vá para 'Nova Proposta'.")

                with col_btn2:
                    if st.button("Arquivar Lead Selecionado"):
                        try:
                            supabase.table("leads_externos").update({
                                "ativo": False,
                                "deleted_at": pd.Timestamp.now().isoformat(),
                                "deleted_reason": "Arquivado manualmente no CRM"
                            }).eq("id", lead_id).execute()

                            st.success("Lead arquivado com sucesso.")
                            st.rerun()

                        except Exception as e:
                            st.error(f"Erro ao arquivar lead: {e}")

                with col_btn3:
                    if st.button("Analisar Balancete"):
                        st.session_state["lead_balancete"] = lead_data
                        st.session_state["menu"] = "Análise do Balancete"
                        st.rerun()
                
    
            else:
                st.info("Nenhum lead recebido ainda.")
    
        except Exception as e:
            st.error(f"Erro ao carregar leads: {e}")
            
    elif menu == "Leads Arquivados":
        st.title("📦 Leads Arquivados")

        try:
            res_leads = supabase.table("leads_externos") \
                .select("*") \
                .eq("ativo", False) \
                .order("deleted_at", desc=True) \
                .execute()

            if not res_leads.data:
                st.info("Nenhum lead arquivado.")
            else:
                df_leads = pd.DataFrame(res_leads.data)

                colunas_exibir = [
                    "id",
                    "nome_empresa",
                    "responsavel",
                    "cnpj",
                    "segmento",
                    "regime",
                    "status",
                    "deleted_at",
                    "deleted_reason"
                ]
                colunas_exibir = [c for c in colunas_exibir if c in df_leads.columns]

                st.dataframe(df_leads[colunas_exibir], use_container_width=True)

                lista_opcoes = [
                    f"{row['id']} | {row.get('nome_empresa', 'Sem nome')} | {row.get('responsavel', '')}"
                    for _, row in df_leads.iterrows()
                ]

                lead_escolhido = st.selectbox(
                    "Selecione um lead para restaurar",
                    lista_opcoes
                )

                if st.button("Restaurar Lead Selecionado"):
                    lead_id = int(lead_escolhido.split("|")[0].strip())

                    supabase.table("leads_externos").update({
                        "ativo": True,
                        "deleted_at": None,
                        "deleted_reason": None
                    }).eq("id", lead_id).execute()

                    st.success("Lead restaurado com sucesso.")
                    st.rerun()

        except Exception as e:
            st.error(f"Erro ao carregar leads arquivados: {e}")
            
    if menu == "Nova Proposta" and (st.session_state.get("lead_em_analise") or {}).get("tipo_servico") in TIPOS:
            proposta_manual(supabase, st.session_state["lead_em_analise"])
    elif menu == "Nova Proposta":
            # Protege a edição de orçamento existente.
            # Se não estivermos editando, garante que uma nova proposta
            # não reutilize o ID de um orçamento anterior.
            if not st.session_state.get("proposta_em_edicao", False):
                st.session_state.pop("orcamento_atual_id", None)
            st.title("📄 Elaboração de Proposta Precificada")
            lead_em_analise = st.session_state.get("lead_em_analise", {})
        
            # 1. Inputs de Identificação e Regime
            c1, c2 = st.columns([2, 1])

            nome_cliente = c1.text_input(
                "Nome da Empresa:",
                value=lead_em_analise.get("nome_empresa", "")
            )
            
            opcoes_regime = [
                "Simples",
                "Presumido",
                "Lucro Real Trimestral",
                "Lucro Real Anual",
            ]
            regime_padrao = lead_em_analise.get("regime", "Simples")
            if regime_padrao not in opcoes_regime:
                regime_padrao = "Simples"
            
            regime_sel = c2.selectbox(
                "Regime Tributário:",
                opcoes_regime,
                index=opcoes_regime.index(regime_padrao)
            )

            st.subheader("Dados de contato do cliente")

            contato_col1, contato_col2 = st.columns(2)

            with contato_col1:
                cnpj_cliente = st.text_input(
                    "CNPJ:",
                    value=str(lead_em_analise.get("cnpj") or ""),
                    key="np_cnpj_cliente"
                )

                responsavel_cliente = st.text_input(
                    "Responsável / Contato:",
                    value=str(lead_em_analise.get("responsavel") or ""),
                    key="np_responsavel_cliente"
                )

            with contato_col2:
                email_cliente = st.text_input(
                    "E-mail:",
                    value=str(lead_em_analise.get("email") or ""),
                    key="np_email_cliente"
                )

                telefone_cliente = st.text_input(
                    "Telefone / WhatsApp:",
                    value=str(
                        lead_em_analise.get("telefone")
                        or lead_em_analise.get("whatsapp")
                        or ""
                    ),
                    key="np_telefone_cliente"
                )

        
            st.divider()
            st.subheader("Informações Gerais")
            
            faturamento_medio_txt = st.text_input(
                "Faturamento médio mensal (R$)",
                value=formatar_numero_br(lead_em_analise.get("faturamento_medio") or 0),
                placeholder="Ex: 1.000.000,00",
                key="np_faturamento_txt"
            )
            
            faturamento_medio = converter_numero_br(faturamento_medio_txt)
            
            descricao_atividades = st.text_area(
                "Breve descrição sobre as atividades exercidas pela empresa",
                value=lead_em_analise.get("descricao_atividades", "") or "",
                key="cli_descricao"
            )
    
            # 2. Seleção de Segmento para carregar as Perguntas
            res_seg = supabase.table("segmentos").select("*").execute()
            lista_s = [s["nome"] for s in res_seg.data] if res_seg.data else []
            
            res_regras = supabase.table("regras_segmento").select("segmentos").execute()
            lista_segmentos = [r["segmentos"] for r in res_regras.data] if res_regras.data else []
    
            segmento_padrao = lead_em_analise.get("segmento", "")
            if segmento_padrao not in lista_segmentos and lista_segmentos:
                segmento_padrao = lista_segmentos[0]
    
            seg_sel = st.selectbox(
                "Selecione o segmento do cliente:",
                lista_segmentos,
                index=lista_segmentos.index(segmento_padrao) if segmento_padrao in lista_segmentos else 0
            )
    
            st.divider()

            # 4. Perguntas Dinâmicas do Segmento + Novo Motor de Precificação
            respostas_lead = lead_em_analise.get("respostas_segmento", {}) or {}
            if not isinstance(respostas_lead, dict):
                respostas_lead = {}

            respostas_formulario = {}
            res_perg_data = []
            
            adicional_filiais = 0.0
            detalhamento_filiais = {}

            if seg_sel:
                try:
                    origem_perguntas = get_origem_perguntas(seg_sel)
                    res_perg_data = get_perguntas_por_origem(origem_perguntas)
            
                    # Regra específica:
                    # Agente de Carga utiliza a base de perguntas de Prestadoras de Serviço,
                    # porém não deve receber a pergunta de alocação de mão de obra por CNO.
                    if str(seg_sel).strip().lower() == "agente de carga":
                        res_perg_data = [
                            p for p in res_perg_data
                            if "alocação de mão de obra por cno"
                            not in str(p.get("pergunta", "")).strip().lower()
                        ]
            
                    st.caption(f"Origem das perguntas utilizada: {origem_perguntas}")
            
                except Exception as e:
                    st.error(f"Erro ao carregar perguntas do segmento: {e}")
                    origem_perguntas = seg_sel
            else:
                origem_perguntas = ""

            if res_perg_data:
                st.subheader(f"📋 Diagnóstico Específico: {seg_sel}")

                for p in res_perg_data:
                    st.markdown(f"**{p['pergunta']}**")

                    pergunta_texto = str(p.get("pergunta", "")).strip()
                    resposta_inicial = respostas_lead.get(pergunta_texto, None)

                    if "Múltipla Escolha" in p["tipo_campo"]:
                        ops = [o.strip() for o in str(p.get("opcoes", "")).split(",") if o.strip()]

                        indice_padrao = 0
                        if resposta_inicial in ops:
                            indice_padrao = ops.index(resposta_inicial)

                        resposta = st.radio(
                            "Selecione uma opção:",
                            ops,
                            index=indice_padrao,
                            key=f"p_{p['id']}"
                        )

                    elif p["tipo_campo"] == "Texto Livre":
                        resposta = st.text_area(
                            "Digite sua resposta:",
                            value=str(resposta_inicial or ""),
                            key=f"p_{p['id']}"
                        )

                    else:
                        valor_inicial = 0
                        try:
                            if resposta_inicial not in [None, ""]:
                                valor_inicial = int(float(resposta_inicial))
                        except:
                            valor_inicial = 0

                        resposta = st.number_input(
                            "Informe a quantidade:",
                            min_value=0,
                            step=1,
                            value=valor_inicial,
                            key=f"p_{p['id']}"
                        )

                    respostas_formulario[pergunta_texto] = resposta

                    if eh_pergunta_filial(pergunta_texto):
                        detalhamento_inicial = respostas_lead.get(
                            CHAVE_DETALHAMENTO_FILIAIS,
                            {}
                        )
                    
                        detalhamento_filiais = renderizar_detalhes_filiais(
                            resposta_possui_filial=resposta,
                            prefixo=f"np_filiais_{p['id']}",
                            respostas_iniciais=detalhamento_inicial,
                        )
                    
                        adicional_filiais = float(
                            detalhamento_filiais.get(
                                "adicional_total",
                                0
                            )
                        )
                    
                        respostas_formulario[
                            CHAVE_DETALHAMENTO_FILIAIS
                        ] = detalhamento_filiais
                    
                    st.write("")

            st.divider()

            # 5. Validação e novo cálculo
            erros = validar_campos_basicos_cliente(nome_cliente, regime_sel, seg_sel)
            for erro in erros:
                st.warning(erro)

            valores = None
            memoria = None

            if not erros:
                try:
                    tabela_base = buscar_tabela_base(seg_sel)
                    preco_base_inicial, faixa_encontrada = buscar_preco_base_inicial(
                        tabela_base=tabela_base,
                        regime=regime_sel,
                        faturamento=faturamento_medio
                    )

                    # Para Agente de Carga, a precificação é própria,
                    # embora o questionário venha de Prestadoras de Serviço.
                    if str(seg_sel).strip().lower() == "agente de carga":
                        origem_precificacao = "Agente de Carga"
                    else:
                        origem_precificacao = origem_perguntas
                    
                    regras_precificacao = buscar_regras_precificacao(origem_precificacao)
                    

                    preco_base_calculado, total_acrescimos, detalhamento_acrescimos = calcular_preco_completo(
                        valor_base=preco_base_inicial,
                        respostas_formulario=respostas_formulario,
                        regras=regras_precificacao,
                        segmento=seg_sel
                    )

                    preco_base_calculado += adicional_filiais
                    total_acrescimos += adicional_filiais
                    
                    if adicional_filiais > 0:
                        detalhamento_acrescimos.append({
                            "regra_id": "FILIAIS",
                            "pergunta": "Filiais sob responsabilidade da Escrita",
                            "resposta": detalhamento_filiais,
                            "valor": adicional_filiais,
                            "tipo": "filiais"
                        })
                    
                    v_bronze = preco_base_calculado 
                    v_prata = preco_base_calculado * 1.15
                    v_ouro = preco_base_calculado * 1.35

                    valores = {
                        "bronze": v_bronze,
                        "prata": v_prata,
                        "ouro": v_ouro
                    }

                    memoria = {
                        "segmento_escolhido": seg_sel,
                        "origem_perguntas": origem_perguntas,
                        "tabela_base": tabela_base,
                        "regime": regime_sel,
                        "faturamento_medio": faturamento_medio,
                        "faixa_encontrada": faixa_encontrada,
                        "preco_base_inicial": preco_base_inicial,
                        "total_acrescimos": total_acrescimos,
                        "detalhamento_acrescimos": detalhamento_acrescimos,
                        "preco_base_calculado": preco_base_calculado,
                        "valor_bronze": v_bronze,
                        "valor_prata": v_prata,
                        "valor_ouro": v_ouro
                    }

                except Exception as e:
                    st.error(f"Erro no cálculo da precificação: {e}")

            # 6. Exibição dos cards
            if valores:
                st.subheader("💰 Opções de Investimento")
                res1, res2, res3 = st.columns(3)

                v_bronze = valores["bronze"]
                v_prata = valores["prata"]
                v_ouro = valores["ouro"]

                res1.markdown(
                    f"""<div class="metric-card"><p>BRONZE </p><h2>{formatar_moeda(v_bronze)}</h2></div>""",
                    unsafe_allow_html=True
                )
                res2.markdown(
                    f"""<div class="metric-card"><p>PRATA </p><h2>{formatar_moeda(v_prata)}</h2></div>""",
                    unsafe_allow_html=True
                )
                res3.markdown(
                    f"""<div class="metric-card"><p>OURO </p><h2>{formatar_moeda(v_ouro)}</h2></div>""",
                    unsafe_allow_html=True
                )

                with st.expander("Ver memória do cálculo"):
                    st.json(memoria)

                st.session_state["proposta_atual"] = {
                    "lead_id": lead_em_analise.get("id"),
                    "cliente": nome_cliente,
                    "cnpj": cnpj_cliente,
                    "responsavel": responsavel_cliente,
                    "email": email_cliente,
                    "telefone": telefone_cliente,

                    "regime": regime_sel,
                    "segmento": seg_sel,
                    "origem_perguntas": origem_perguntas,
                    "tabela_base": memoria["tabela_base"],
                    "faturamento_medio": faturamento_medio,
                    "descricao_atividades": descricao_atividades,
                    "respostas_formulario": respostas_formulario,
                    "preco_base_inicial": memoria["preco_base_inicial"],
                    "total_acrescimos": memoria["total_acrescimos"],
                    "preco_base_calculado": memoria["preco_base_calculado"],
                    "valor_bronze": v_bronze,
                    "valor_prata": v_prata,
                    "valor_ouro": v_ouro,
                    "valor_escolhido": v_prata
                }

                if st.button(
                    "➡️ Revisar Proposta Comercial",
                    use_container_width=True
                ):
                    st.session_state["proximo_menu"] = "Proposta Comercial"
                    st.rerun()

    
    # --- MÓDULOS DE APOIO (MANTIDOS E INTEGRADOS) ---
    
    elif menu == "Proposta Comercial":
        cabecalho_pagina(
            "Proposta Comercial",
            "Revise valores, dados do cliente, plano e documentos antes do envio."
        )
        proposta_atual = st.session_state.get("proposta_atual", {})

        nome_empresa = proposta_atual.get("cliente", "")
        segmento = proposta_atual.get("segmento", "")
        regime = proposta_atual.get("regime", "")
        cnpj_cliente = proposta_atual.get("cnpj", "")
        responsavel_cliente = proposta_atual.get("responsavel", "")
        email_cliente = proposta_atual.get("email", "")
        telefone_cliente = proposta_atual.get("telefone", "")
        tabela_base = proposta_atual.get("tabela_base", "")
        faturamento_medio = proposta_atual.get("faturamento_medio", 0.0)
        preco_base_inicial = proposta_atual.get("preco_base_inicial", 0.0)
        total_acrescimos = proposta_atual.get("total_acrescimos", 0.0)
        preco_base_calculado = proposta_atual.get("preco_base_calculado", 0.0)

        valor_bronze = proposta_atual.get("valor_bronze", 0.0)
        valor_prata = proposta_atual.get("valor_prata", 0.0)
        valor_ouro = proposta_atual.get("valor_ouro", 0.0)

        if not nome_empresa:
            st.warning("Gere uma proposta primeiro na tela 'Nova Proposta'.")
        else:
            col_editar, col_status = st.columns([1, 3])

            with col_editar:
                if st.button(
                    "✏️ Editar dados e respostas",
                    use_container_width=True
                ):
                    proposta = st.session_state.get(
                        "proposta_atual",
                        {}
                    )
            
                    st.session_state["lead_em_analise"] = {
                        "id": proposta.get("lead_id"),
                        "nome_empresa": proposta.get("cliente", ""),
                        "cnpj": proposta.get("cnpj", ""),
                        "responsavel": proposta.get("responsavel", ""),
                        "email": proposta.get("email", ""),
                        "telefone": proposta.get("telefone", ""),
                        "whatsapp": proposta.get("telefone", ""),
                        "regime": proposta.get("regime", ""),
                        "segmento": proposta.get("segmento", ""),
                        "faturamento_medio": proposta.get(
                            "faturamento_medio",
                            0
                        ),
                        "descricao_atividades": proposta.get(
                            "descricao_atividades",
                            ""
                        ),
                        "respostas_segmento": proposta.get(
                            "respostas_formulario",
                            {}
                        ),
                    }
            
                    # Mantém o modo de edição somente quando existe
                    # um orçamento previamente aberto para edição.
                    st.session_state["proposta_em_edicao"] = bool(
                        st.session_state.get("proposta_em_edicao", False)
                        and st.session_state.get("orcamento_atual_id")
                    )
                    st.session_state["proximo_menu"] = "Nova Proposta"
            
                    st.rerun()
            st.subheader("Resumo da Proposta")
            c1, c2 = st.columns(2)

            with c1:
                st.text_input("Empresa", value=nome_empresa, disabled=True)
                st.text_input("Segmento", value=segmento, disabled=True)
                st.text_input("Regime", value=regime, disabled=True)

            with c2:
                st.text_input("Tabela Base Utilizada", value=tabela_base, disabled=True)
                st.text_input("Faturamento Médio", value=formatar_moeda(faturamento_medio), disabled=True)
                 
                st.subheader("Dados do cliente")

                contato1, contato2 = st.columns(2)
    
                with contato1:
                    st.text_input(
                        "CNPJ",
                        value=cnpj_cliente,
                        disabled=True,
                        key="pc_cnpj"
                    )
    
                    st.text_input(
                        "Responsável / Contato",
                        value=responsavel_cliente,
                        disabled=True,
                        key="pc_responsavel"
                    )
    
                with contato2:
                    st.text_input(
                        "E-mail",
                        value=email_cliente,
                        disabled=True,
                        key="pc_email"
                    )
    
                    st.text_input(
                        "Telefone / WhatsApp",
                        value=telefone_cliente,
                        disabled=True,
                        key="pc_telefone"
                    )
                    
            st.divider()

            st.subheader("Formação do Preço")
            c3, c4, c5 = st.columns(3)

            with c3:
                st.text_input("Preço Base Inicial", value=formatar_moeda(preco_base_inicial), disabled=True)

            with c4:
                st.text_input("Acréscimos do Questionário", value=formatar_moeda(total_acrescimos), disabled=True)

            with c5:
                st.text_input("Preço Base Calculado", value=formatar_moeda(preco_base_calculado), disabled=True)

            st.divider()

            st.subheader("Plano a Apresentar")
            opcao_valor = st.selectbox(
                "Selecione o plano comercial",
                ["Bronze", "Prata", "Ouro"],
                index=1
            )

            if opcao_valor == "Bronze":
                valor_apresentado = valor_bronze
            elif opcao_valor == "Ouro":
                valor_apresentado = valor_ouro
            else:
                valor_apresentado = valor_prata

            st.info(f"Valor calculado do plano {opcao_valor}: {formatar_moeda(valor_apresentado)}")

            valor_editado_txt = st.text_input(
                "Valor final da proposta (editável)",
                value=formatar_numero_br(valor_apresentado),
                placeholder="Ex: 2.500,00",
                key="valor_final_proposta_txt"
            )
            
            valor_final_proposta = converter_numero_br(valor_editado_txt)
            
            proposta_atual["plano_escolhido"] = opcao_valor
            proposta_atual["valor_escolhido"] = valor_final_proposta
            proposta_atual["valor_calculado_original"] = valor_apresentado
            
            st.session_state["proposta_atual"] = proposta_atual

            c6, c7, c8 = st.columns(3)

            with c6:
                st.markdown(
                    f"""<div class="metric-card"><p>BRONZE</p><h2>{formatar_moeda(valor_bronze)}</h2></div>""",
                    unsafe_allow_html=True
                )

            with c7:
                st.markdown(
                    f"""<div class="metric-card"><p>PRATA</p><h2>{formatar_moeda(valor_prata)}</h2></div>""",
                    unsafe_allow_html=True
                )

            with c8:
                st.markdown(
                    f"""<div class="metric-card"><p>OURO</p><h2>{formatar_moeda(valor_ouro)}</h2></div>""",
                    unsafe_allow_html=True
                )

            st.info(
                f"Plano selecionado: {opcao_valor} | "
                f"Valor calculado: {formatar_moeda(valor_apresentado)} | "
                f"Valor final editado: {formatar_moeda(valor_final_proposta)}"
            )

            st.subheader("Serviços contratados")

            servicos_contratados = st.multiselect(
                "Selecione os serviços incluídos na proposta:",
                ["Contábil", "Fiscal", "Pessoal", "Societário"],
                default=["Contábil", "Fiscal", "Pessoal", "Societário"]
            )
            
            if not servicos_contratados:
                st.warning("Selecione pelo menos um serviço para gerar a proposta.")
                
            with st.expander("Ver detalhes do cálculo da proposta"):
                st.json(proposta_atual)

            st.divider()

            
            st.divider()

            col_pdf1, col_pdf2 = st.columns(2)

            with col_pdf1:
                gerar_alta = st.button("📄 Gerar PDF Alta Qualidade")
            
            with col_pdf2:
                gerar_email = st.button("📩 Gerar PDF Leve para E-mail")
            
            if gerar_alta or gerar_email:
                if not servicos_contratados:
                    st.error("Selecione pelo menos um serviço contratado antes de gerar a proposta.")
                    st.stop()
            
                try:
                    versao_pdf = "alta" if gerar_alta else "email"
            
                    caminho_pdf = gerar_pdf_proposta_html(
                        nome_empresa=nome_empresa,
                        plano=opcao_valor,
                        valor_mensal=valor_final_proposta,
                        servicos_contratados=servicos_contratados,
                    
                        respostas_cliente=proposta_atual.get("respostas_formulario", {}),
                       
                        cnpj=cnpj_cliente,
                        responsavel=responsavel_cliente,
                        email=email_cliente,
                        telefone=telefone_cliente,
                        
                        faturamento_medio=proposta_atual.get("faturamento_medio", 0),
                        regime=proposta_atual.get("regime", ""),
                        segmento=proposta_atual.get("segmento", ""),
                        tabela_base=proposta_atual.get("tabela_base", ""),
                        preco_base_inicial=proposta_atual.get("preco_base_inicial", 0),
                        total_acrescimos=proposta_atual.get("total_acrescimos", 0),
                    
                        versao=versao_pdf
                    )
            
                    st.session_state["pdf_proposta_path"] = caminho_pdf
                    st.session_state["pdf_proposta_versao"] = versao_pdf
                    
                                       
                    try:
                        dados_orcamento = {
                            "lead_id": proposta_atual.get("lead_id"),
                            "cliente": nome_empresa,
                            "cnpj": cnpj_cliente,
                            "responsavel": responsavel_cliente,
                            "email": email_cliente,
                            "telefone": telefone_cliente,

                            "segmento": segmento,
                            "regime": regime,
                            "plano": opcao_valor,
                            "valor_calculado": valor_apresentado,
                            "valor_final": valor_final_proposta,
                            "servicos_contratados": servicos_contratados,
                            "respostas_formulario": proposta_atual.get("respostas_formulario", {}),
                            "proposta_json": proposta_atual,
                            "status": "Em aberto",
                            "ativo": True
                        }
                    
                        # =========================================================
                        # PROTEÇÃO CONTRA TROCA INDEVIDA DE CLIENTE
                        # =========================================================
                        
                        em_edicao = st.session_state.get("proposta_em_edicao", False)
                        
                        lead_proposta = proposta_atual.get("lead_id")
                        
                        lead_carregado = (
                            st.session_state.get("lead_em_analise") or {}
                        ).get("id")
                        
                        if (
                            em_edicao
                            and lead_proposta is not None
                            and lead_carregado is not None
                            and str(lead_proposta) != str(lead_carregado)
                        ):
                            raise ValueError(
                                "Operação bloqueada: o lead carregado não corresponde "
                                "ao cliente da proposta em edição. "
                                "Abra novamente o orçamento correto."
                            )
                        
                        orcamento_id = (
                            st.session_state.get("orcamento_atual_id")
                            if em_edicao
                            else None
                        )
                        
                        if em_edicao and not orcamento_id:
                            raise ValueError(
                                "A proposta está em modo de edição, mas não possui "
                                "um orçamento identificado. Abra novamente o orçamento."
                            )
                        
                        if orcamento_id:
                            # =========================================================
                            # SEGURANÇA: VALIDAR ORÇAMENTO ANTES DE ATUALIZAR
                            # =========================================================
                        
                            # Consulta o orçamento que será atualizado.
                            consulta_orcamento = (
                                supabase.table("orcamentos")
                                .select("id, cliente, lead_id")
                                .eq("id", orcamento_id)
                                .limit(1)
                                .execute()
                            )
                        
                            if not consulta_orcamento.data:
                                raise ValueError(
                                    f"O orçamento nº {orcamento_id} não foi encontrado. "
                                    "Nenhuma alteração foi realizada."
                                )
                        
                            orcamento_existente = consulta_orcamento.data[0]
                        
                            # Identifica o lead da proposta atual.
                            lead_atual = proposta_atual.get("lead_id")
                            lead_existente = orcamento_existente.get("lead_id")
                        
                            # Se ambos possuem lead, os identificadores devem coincidir.
                            if lead_atual is not None and lead_existente is not None:
                                if str(lead_atual) != str(lead_existente):
                                    raise ValueError(
                                        f"Operação bloqueada: o orçamento nº {orcamento_id} "
                                        "pertence a outro lead."
                                    )
                        
                            # Também confere o nome da empresa.
                            nome_existente = str(
                                orcamento_existente.get("cliente") or ""
                            ).strip().casefold()
                        
                            nome_atual = str(nome_empresa or "").strip().casefold()
                        
                            if nome_existente != nome_atual:
                                raise ValueError(
                                    f"Operação bloqueada: o orçamento nº {orcamento_id} "
                                    f"está cadastrado para '{orcamento_existente.get('cliente')}', "
                                    f"mas a proposta atual pertence a '{nome_empresa}'."
                                )
                        
                            # Validação concluída: atualiza o orçamento existente.
                            res_orc = (
                                supabase.table("orcamentos")
                                .update(dados_orcamento)
                                .eq("id", orcamento_id)
                                .execute()
                            )
                        
                            # Mantém o orçamento em modo de edição.
                            # Assim, novas gerações de PDF atualizam o mesmo orçamento,
                            # preservando seu número original.
                            st.session_state["proposta_em_edicao"] = True
                            st.session_state["orcamento_atual_id"] = orcamento_id
                            
                        else:
                            # Primeira gravação desta proposta:
                            # cria o orçamento uma única vez.
                            res_orc = (
                                supabase.table("orcamentos")
                                .insert(dados_orcamento)
                                .execute()
                            )
                        
                            if res_orc.data:
                                orcamento_id = res_orc.data[0]["id"]
                            
                                # Guarda o número do orçamento recém-criado.
                                st.session_state["orcamento_atual_id"] = orcamento_id
                            
                                # A partir da primeira gravação, novas gerações
                                # de PDF devem atualizar o mesmo orçamento.
                                st.session_state["proposta_em_edicao"] = True
                        
                        if res_orc.data and orcamento_id:

                            # =========================================================
                            # SINCRONIZA ORÇAMENTO COM HISTÓRICO / PIPELINE COMERCIAL
                            # =========================================================
                            try:
                                res_hist = (
                                    supabase
                                    .table("historico_vendas")
                                    .select("id")
                                    .eq("orcamento_id", orcamento_id)
                                    .limit(1)
                                    .execute()
                                )
                        
                                dados_historico = {
                                    "orcamento_id": orcamento_id,
                                    "cliente": nome_empresa,
                                    "segmento": segmento,
                                    "valor_total": valor_final_proposta,
                                    "lead_id": proposta_atual.get("lead_id"),
                                    "responsavel": responsavel_cliente,
                                    "descricao_atividades": proposta_atual.get(
                                        "descricao_atividades",
                                        ""
                                    ),
                                    "faturamento_medio": proposta_atual.get(
                                        "faturamento_medio",
                                        0
                                    ),
                                    "regime": regime,
                                    "ativo": True
                                }
                        
                                if res_hist.data:
                                    # Já existe no pipeline: atualiza sem duplicar
                                    historico_id = res_hist.data[0]["id"]
                        
                                    (
                                        supabase
                                        .table("historico_vendas")
                                        .update(dados_historico)
                                        .eq("id", historico_id)
                                        .execute()
                                    )
                        
                                else:
                                    # Ainda não existe: cria no pipeline
                                    dados_historico["status_comercial"] = "Em aberto"
                        
                                    (
                                        supabase
                                        .table("historico_vendas")
                                        .insert(dados_historico)
                                        .execute()
                                    )
                        
                            except Exception as erro_historico:
                                st.warning(
                                    "Orçamento salvo, mas houve erro ao sincronizar "
                                    f"com o Pipeline Comercial: {erro_historico}"
                                )
                        
                            try:
                                pasta_drive_id = st.secrets["drive_propostas_folder_id"]
                        
                                pdf_info = upload_pdf_proposta_para_drive(
                                    caminho_pdf=caminho_pdf,
                                    nome_empresa=nome_empresa,
                                    orcamento_id=orcamento_id,
                                    pasta_drive_id=pasta_drive_id
                                )
                        
                                supabase.table("orcamentos").update({
                                    "pdf_nome": pdf_info["pdf_nome"],
                                    "pdf_drive_file_id": pdf_info["pdf_drive_file_id"],
                                    "pdf_drive_link": pdf_info["pdf_drive_link"]
                                }).eq("id", orcamento_id).execute()
                        
                                st.success("Orçamento salvo no CRM e PDF enviado para o Drive com sucesso.")
                        
                            except Exception as erro_drive:
                                st.warning(f"Orçamento salvo, mas erro ao enviar PDF para o Drive: {erro_drive}")
                        
                        else:
                            st.warning("PDF gerado, mas o orçamento não foi salvo no CRM.")
                    
                    except Exception as erro:
                        st.error(
                            "Não foi possível salvar o orçamento no CRM. "
                            f"Detalhes: {erro}"
                        )
                    
                        # Interrompe o processamento para evitar
                        # uma confirmação incorreta de sucesso.
                        st.stop()
                    
                    if versao_pdf == "email":
                        st.success("PDF leve para e-mail preparado com sucesso.")
                    else:
                        st.success("PDF em alta qualidade preparado com sucesso.")
            
                except Exception as e:
                    st.error(f"Erro ao preparar PDF profissional: {e}")
                    
            caminho_pdf = st.session_state.get("pdf_proposta_path")

            if caminho_pdf and os.path.exists(caminho_pdf):
                with open(caminho_pdf, "rb") as arquivo_pdf:
                    st.download_button(
                        label="⬇️ Baixar PDF da Proposta",
                        data=arquivo_pdf,
                        file_name=f"proposta_{nome_empresa.replace(' ', '_')}_{st.session_state.get('pdf_proposta_versao', 'alta')}.pdf",
                        mime="application/pdf"
                    )
                st.divider()
                st.subheader("📧 Enviar proposta")
                
                email_cliente = st.text_input(
                    "E-mail destinatário",
                    value=proposta_atual.get("email", "")
                )
                
                assunto_email = st.text_input(
                    "Assunto",
                    value="Proposta Comercial - Escrita Contabilidade"
                )
                
                mensagem_email = st.text_area(
                    "Mensagem",
                    value="""
                Olá,
                
                Segue em anexo a proposta comercial elaborada pela Escrita Contabilidade.
                
                Permanecemos à disposição para esclarecer dúvidas.
                
                Atenciosamente,
                Equipe Escrita Contabilidade
                """
                )
                
                if st.button("Enviar proposta por e-mail"):
                
                    try:
                
                        enviar_email_proposta(
                            destinatario=email_cliente,
                            assunto=assunto_email,
                            mensagem=mensagem_email,
                            caminho_pdf=caminho_pdf
                        )
                
                        st.success("Proposta enviada com sucesso")
                
                    except Exception as e:
                
                        st.error(f"Erro ao enviar: {e}")

    elif menu == "Dashboard Comercial":
        tela_dashboard_comercial(supabase)

    elif menu == "Análise do Balancete":
        tela_analise_balancete(supabase)
    
    elif menu == "Orçamentos":
        st.title("📂 Orçamentos")

        try:
            res_orc = supabase.table("orcamentos") \
                .select("*") \
                .eq("ativo", True) \
                .order("created_at", desc=True) \
                .execute()

            if not res_orc.data:
                st.info("Nenhum orçamento salvo ainda.")
            else:
                df_orc = pd.DataFrame(res_orc.data)

                colunas = [
                    "id",
                    "cliente",
                    "cnpj",
                    "responsavel",
                    "email",
                    "telefone",
                    "segmento",
                    "regime",
                    "plano",
                    "valor_final",
                    "status",
                    "created_at",
                    "pdf_drive_link"
                ]

                colunas = [c for c in colunas if c in df_orc.columns]

                st.dataframe(df_orc[colunas], use_container_width=True)

                opcoes = [
                    f"{row['id']} | {row.get('cliente', '')} | {row.get('status', '')}"
                    for _, row in df_orc.iterrows()
                ]

                escolhido = st.selectbox("Selecione um orçamento", opcoes)

                orcamento_id = int(escolhido.split("|")[0].strip())
                orc = df_orc[df_orc["id"] == orcamento_id].iloc[0].to_dict()

                st.subheader("Editar orçamento")

                novo_status = st.selectbox(
                    "Status",
                    ["Em aberto", "Proposta enviada", "Negociação", "Fechado", "Perdido", "Arquivado"],
                    index=["Em aberto", "Proposta enviada", "Negociação", "Fechado", "Perdido", "Arquivado"].index(
                        orc.get("status") if orc.get("status") in ["Em aberto", "Proposta enviada", "Negociação", "Fechado", "Perdido", "Arquivado"] else "Em aberto"
                    )
                )

                novo_valor_txt = st.text_input(
                    "Valor final",
                    value=formatar_numero_br(orc.get("valor_final") or 0)
                )

                novo_valor = converter_numero_br(novo_valor_txt)

                servicos_atuais = orc.get("servicos_contratados")

                if not isinstance(servicos_atuais, list):
                    servicos_atuais = []

                novos_servicos = st.multiselect(
                    "Serviços contratados",
                    ["Contábil", "Fiscal", "Pessoal", "Societário"],
                    default=servicos_atuais
                )

                st.divider()

                if st.button(
                    "✏️ Abrir proposta completa para edição",
                    use_container_width=True
                ):
                    proposta_salva = orc.get("proposta_json")
                
                    if not isinstance(proposta_salva, dict):
                        proposta_salva = {}
                
                    respostas_salvas = orc.get("respostas_formulario")
                
                    if not isinstance(respostas_salvas, dict):
                        respostas_salvas = {}
                
                    # Identifica exatamente qual orçamento está sendo editado
                    st.session_state["orcamento_atual_id"] = orcamento_id
                    st.session_state["proposta_em_edicao"] = True
                
                    # Reconstrói a proposta salva
                    st.session_state["proposta_atual"] = {
                        **proposta_salva,
                        "cliente": orc.get("cliente") or proposta_salva.get("cliente", ""),
                        "cnpj": orc.get("cnpj") or proposta_salva.get("cnpj", ""),
                        "responsavel": orc.get("responsavel") or proposta_salva.get("responsavel", ""),
                        "email": orc.get("email") or proposta_salva.get("email", ""),
                        "telefone": orc.get("telefone") or proposta_salva.get("telefone", ""),
                        "segmento": orc.get("segmento") or proposta_salva.get("segmento", ""),
                        "regime": orc.get("regime") or proposta_salva.get("regime", ""),
                        "respostas_formulario": respostas_salvas,
                    }
                
                    # Prepara os dados que a tela Nova Proposta já sabe carregar
                    st.session_state["lead_em_analise"] = {
                        "id": proposta_salva.get("lead_id"),
                        "nome_empresa": orc.get("cliente") or proposta_salva.get("cliente", ""),
                        "cnpj": orc.get("cnpj") or proposta_salva.get("cnpj", ""),
                        "responsavel": orc.get("responsavel") or proposta_salva.get("responsavel", ""),
                        "email": orc.get("email") or proposta_salva.get("email", ""),
                        "telefone": orc.get("telefone") or proposta_salva.get("telefone", ""),
                        "whatsapp": orc.get("telefone") or proposta_salva.get("telefone", ""),
                        "regime": orc.get("regime") or proposta_salva.get("regime", ""),
                        "segmento": orc.get("segmento") or proposta_salva.get("segmento", ""),
                        "faturamento_medio": proposta_salva.get("faturamento_medio", 0),
                        "descricao_atividades": proposta_salva.get(
                            "descricao_atividades",
                            ""
                        ),
                        "respostas_segmento": respostas_salvas,
                        "tipo_servico": proposta_salva.get("tipo_servico", "Contabilidade"),
                    }
                
                    # Usa o mecanismo de navegação que já corrigimos anteriormente
                    st.session_state["proximo_menu"] = "Nova Proposta"
                
                    st.rerun()
                

                col_salvar, col_arquivar = st.columns(2)

                with col_salvar:
                    if st.button(
                        "💾 Salvar alterações do orçamento",
                        use_container_width=True
                    ):
                        try:
                            supabase.table("orcamentos").update({
                                "status": novo_status,
                                "valor_final": novo_valor,
                                "servicos_contratados": novos_servicos,
                                "updated_at": pd.Timestamp.now().isoformat()
                            }).eq("id", orcamento_id).execute()
                
                            # Mantém o valor do Pipeline sincronizado
                            supabase.table("historico_vendas").update({
                                "valor_total": novo_valor
                            }).eq("orcamento_id", orcamento_id).execute()
                
                            st.success("Orçamento atualizado com sucesso.")
                            st.rerun()
                
                        except Exception as e:
                            st.error(f"Erro ao atualizar orçamento: {e}")
                
                with col_arquivar:
                    if st.button(
                        "📦 Arquivar proposta",
                        use_container_width=True
                    ):
                        try:
                            # Arquiva a proposta
                            supabase.table("orcamentos").update({
                                "ativo": False,
                                "updated_at": pd.Timestamp.now().isoformat()
                            }).eq("id", orcamento_id).execute()
                
                            # Retira a mesma proposta do Pipeline
                            supabase.table("historico_vendas").update({
                                "ativo": False
                            }).eq("orcamento_id", orcamento_id).execute()
                
                            st.success("Proposta arquivada com sucesso.")
                            st.rerun()
                
                        except Exception as e:
                            st.error(f"Erro ao arquivar proposta: {e}")
                
                # Exibe o botão somente quando existe um link válido.
                pdf_link = orc.get("pdf_drive_link")
                
                if isinstance(pdf_link, str) and pdf_link.strip().startswith(
                    ("https://", "http://")
                ):
                    st.link_button(
                        "Abrir PDF no Drive",
                        pdf_link.strip()
                    )
        except Exception as e:
            import traceback
        
            st.error(f"Erro ao carregar orçamentos: {e}")
            st.code(traceback.format_exc(), language="python")
            
    elif menu == "Propostas Arquivadas":
        st.title("📦 Propostas Arquivadas")

        try:
            # Busca somente propostas arquivadas
            res_orc = (
                supabase.table("orcamentos")
                .select("*")
                .eq("ativo", False)
                .order("updated_at", desc=True)
                .execute()
            )

            if not res_orc.data:
                st.info("Nenhuma proposta arquivada.")

            else:
                df_arq = pd.DataFrame(res_orc.data)

                # Colunas exibidas na tabela
                colunas = [
                    "id",
                    "cliente",
                    "cnpj",
                    "responsavel",
                    "segmento",
                    "regime",
                    "plano",
                    "valor_final",
                    "status",
                    "created_at",
                    "updated_at",
                ]

                colunas = [
                    c for c in colunas
                    if c in df_arq.columns
                ]

                st.dataframe(
                    df_arq[colunas],
                    use_container_width=True
                )

                st.divider()

                # Seleção da proposta arquivada
                opcoes = [
                    (
                        f"{row['id']} | "
                        f"{row.get('cliente', '')} | "
                        f"{row.get('status', '')}"
                    )
                    for _, row in df_arq.iterrows()
                ]

                escolhido = st.selectbox(
                    "Selecione uma proposta arquivada",
                    opcoes,
                    key="proposta_arquivada_selecionada"
                )

                orcamento_id = int(
                    escolhido.split("|")[0].strip()
                )

                orc = (
                    df_arq[
                        df_arq["id"] == orcamento_id
                    ]
                    .iloc[0]
                    .to_dict()
                )

                st.subheader("Proposta selecionada")

                col1, col2, col3 = st.columns(3)

                with col1:
                    st.write(
                        f"**Cliente:** "
                        f"{orc.get('cliente', '')}"
                    )

                with col2:
                    st.write(
                        f"**Plano:** "
                        f"{orc.get('plano', '')}"
                    )

                with col3:
                    st.write(
                        f"**Valor:** "
                        f"{formatar_moeda(orc.get('valor_final') or 0)}"
                    )

                st.divider()

                st.warning(
                    "Ao restaurar esta proposta, ela voltará para "
                    "o menu Orçamentos e também para o Pipeline Comercial."
                )

                if st.button(
                    "♻️ Restaurar proposta",
                    type="primary",
                    use_container_width=True,
                    key=f"restaurar_proposta_{orcamento_id}"
                ):
                    try:
                        # Reativa o orçamento
                        supabase.table("orcamentos").update({
                            "ativo": True,
                            "updated_at": pd.Timestamp.now().isoformat()
                        }).eq(
                            "id",
                            orcamento_id
                        ).execute()

                        # Reativa também o registro correspondente
                        # no Pipeline Comercial
                        supabase.table("historico_vendas").update({
                            "ativo": True
                        }).eq(
                            "orcamento_id",
                            orcamento_id
                        ).execute()

                        st.success(
                            "Proposta restaurada com sucesso. "
                            "Ela voltou para Orçamentos e para o Pipeline Comercial."
                        )

                        st.rerun()

                    except Exception as e:
                        st.error(
                            f"Erro ao restaurar proposta: {e}"
                        )

                if orc.get("pdf_drive_link"):
                    st.link_button(
                        "📄 Abrir PDF arquivado no Drive",
                        orc.get("pdf_drive_link")
                    )

        except Exception as e:
            st.error(
                f"Erro ao carregar propostas arquivadas: {e}"
            )

    elif menu == "Monitoramento de Produção":
        tela_monitoramento_producao(supabase)
        
    elif menu == "Dashboard de Custos":
        st.title("💰 Configuração de Custos Operacionais")
        
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Custos de Estrutura")
            f_folha = st.number_input("Total Folha + Encargos (R$)", value=get_config_val('total_folha'))
            f_fixas = st.number_input("Despesas Fixas (Sistemas/Aluguel) (R$)", value=get_config_val('despesas_fixas'))
            f_imposto = st.number_input("Imposto Médio s/ Faturamento (%)", value=get_config_val('impostos_faturamento'))
        
        with col2:
            st.subheader("Capacidade Produtiva")
            f_horas = st.number_input("Horas Úteis por Colaborador/Mês", value=get_config_val('horas_uteis_mes'))
            f_equipe = st.number_input("Quantidade de Colaboradores", value=get_config_val('num_colaboradores'))
    
        if st.button("💾 Salvar e Atualizar Custo-Hora"):
            configs = [
                {"chave": "total_folha", "valor": f_folha},
                {"chave": "despesas_fixas", "valor": f_fixas},
                {"chave": "impostos_faturamento", "valor": f_imposto},
                {"chave": "horas_uteis_mes", "valor": f_horas},
                {"chave": "num_colaboradores", "valor": f_equipe}
            ]
            for c in configs:
                supabase.table("configuracao_operacional").upsert(c, on_conflict="chave").execute()
            st.success("Custo-Hora atualizado!")
            st.rerun()
    
        c_hora = calcular_custo_hora_real()
        st.divider()
        st.markdown(f"""<div class="metric-card"><p>Custo Hora Atual</p><h2>{formatar_moeda(c_hora)}</h2></div>""", unsafe_allow_html=True)
    
    elif menu == "Link para Cliente":
        st.title("🔗 Coleta Externa de Dados")
        st.info("Envie o link abaixo para o prospecto preencher as informações iniciais.")
        st.code("https://crm-escrita-contabilidade.streamlit.app/?modo=cliente&embed=true")
        st.write("Fiscal")
        st.code("https://crm-escrita-contabilidade.streamlit.app/?modo=fiscal&embed=true")
        st.write("Folha de pagamento")
        st.code("https://crm-escrita-contabilidade.streamlit.app/?modo=folha&embed=true")
        
        st.divider()
        st.subheader("📥 Leads Recebidos")
        try:
            res = supabase.table("leads_externos").select("*").order("created_at", desc=True).execute()
            if res.data:
                st.dataframe(pd.DataFrame(res.data), use_container_width=True)
            else:
                st.write("Nenhum lead preenchido ainda.")
        except Exception as e:
            st.error(f"Erro ao carregar leads: {e}")
   
    elif menu == "Radar":
        tela_radar(supabase)

    elif menu == "Grupos Econômicos":
        tela_grupos_economicos(supabase)
    
    elif menu == "Matriz de Precificação":
        tela_exportar_matriz_precificacao(supabase)

    elif menu == "Administração da Precificação":
        tela_admin_precificacao(supabase)

    elif menu == "Analista IA":
        tela_analista_ia(supabase)
    
    elif menu == "Pipeline Comercial":
        tela_pipeline_comercial(supabase)

    elif menu == "Auditoria Comercial":
        tela_auditoria_comercial(supabase)
    
    elif menu == "Configurações":
        st.title("⚙️ Painel de Controle e Cadastros")
        t1, t2, t3, t4 = st.tabs(["Segmentos e Perguntas", "Preços Avulsos", "Pesos de Esforço", "Custos Fixos"])
        
        with t1:
            st.subheader("1. Gestão de Segmentos")
            col_seg1, col_seg2 = st.columns([1, 2])
            with col_seg1:
                n_seg = st.text_input("Novo Segmento (Ex: Clínica):")
                if st.button("Salvar Segmento"):
                    supabase.table("segmentos").insert({"nome": n_seg}).execute()
                    st.rerun()
            with col_seg2:
                res_s = supabase.table("segmentos").select("*").execute()
                if res_s.data:
                    df_s = pd.DataFrame(res_s.data)
                    st.write("Segmentos Cadastrados:")
                    st.dataframe(df_s[['nome']], use_container_width=True)
    
            st.divider()
            st.subheader("2. Gestão de Perguntas")
            with st.form("nova_pergunta"):
                f_seg = st.selectbox("Segmento Alvo", [s['nome'] for s in res_s.data] if res_s.data else [])
                f_tipo = st.selectbox("Tipo", ["Múltipla Escolha", "Número (Multiplicador)"])
                f_perg = st.text_input("Pergunta")
                f_opt = st.text_input("Opções (Ex: Sim, Não ou Pequeno, Médio)")
                f_pesos = st.text_input("Pesos (Ex: 100, 0 ou 50, 150)")
                if st.form_submit_button("Salvar Pergunta"):
                    erros = validar_pergunta_segmento(f_tipo, f_perg, f_opt, f_pesos)

                    if erros:
                        for erro in erros:
                            st.warning(erro)
                    else:
                        try:
                            supabase.table("perguntas").insert({
                                "segmento": f_seg,
                                "pergunta": f_perg,
                                "tipo_campo": f_tipo,
                                "opcoes": f_opt,
                                "pesos_opcoes": f_pesos
                            }).execute()
                            st.success("Pergunta salva!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao salvar pergunta: {e}")
    
            # Visualização das Perguntas com Filtro
            st.write("---")
            st.write("🔍 Perguntas Existentes")
            res_origens = supabase.table("perguntas").select("origem").execute()

            lista_origens = sorted(list({
                r.get("origem")
                for r in res_origens.data
                if r.get("origem")
            })) if res_origens.data else []
            
            filtro_p = st.selectbox(
                "Filtrar por origem das perguntas:",
                ["Todos"] + lista_origens
            )
            
            query_p = supabase.table("perguntas").select("*")
            
            if filtro_p != "Todos":
                query_p = query_p.eq("origem", filtro_p)
            
            res_p = query_p.order("origem").order("ordem").order("id").execute()
            if res_p.data:
                df_perg = pd.DataFrame(res_p.data)
            
                colunas_desejadas = ['origem', 'pergunta', 'tipo_campo', 'opcoes', 'pesos_opcoes']
                colunas_existentes = [c for c in colunas_desejadas if c in df_perg.columns]
            
                st.dataframe(df_perg[colunas_existentes], use_container_width=True)
                st.divider()
                st.subheader("✏️ Editar pergunta existente")
                
                opcoes_perguntas = [
                    f"{row['id']} | {row.get('origem', '')} | {row.get('pergunta', '')[:80]}"
                    for _, row in df_perg.iterrows()
                ]
                
                pergunta_escolhida = st.selectbox(
                    "Selecione a pergunta para editar:",
                    opcoes_perguntas
                )
                
                id_pergunta = int(pergunta_escolhida.split("|")[0].strip())
                linha = df_perg[df_perg["id"] == id_pergunta].iloc[0].to_dict()
                
                with st.form("editar_pergunta_existente"):
                    nova_origem = st.text_input("Origem", value=str(linha.get("origem") or ""))
                    nova_ordem = st.number_input("Ordem", value=int(linha.get("ordem") or 0), step=1)
                    nova_pergunta = st.text_area("Pergunta", value=str(linha.get("pergunta") or ""))
                    novo_tipo = st.selectbox(
                        "Tipo de campo",
                        ["Múltipla Escolha", "Texto Livre", "Número (Multiplicador)"],
                        index=["Múltipla Escolha", "Texto Livre", "Número (Multiplicador)"].index(
                            linha.get("tipo_campo") if linha.get("tipo_campo") in ["Múltipla Escolha", "Texto Livre", "Número (Multiplicador)"] else "Texto Livre"
                        )
                    )
                    novas_opcoes = st.text_input("Opções", value=str(linha.get("opcoes") or ""))
                    novos_pesos = st.text_input("Pesos", value=str(linha.get("pesos_opcoes") or ""))
                
                    salvar_edicao = st.form_submit_button("Salvar edição da pergunta")
                
                    if salvar_edicao:
                        try:
                            supabase.table("perguntas").update({
                                "origem": nova_origem,
                                "ordem": nova_ordem,
                                "pergunta": nova_pergunta,
                                "tipo_campo": novo_tipo,
                                "opcoes": novas_opcoes,
                                "pesos_opcoes": novos_pesos
                            }).eq("id", id_pergunta).execute()
                
                            st.success("Pergunta atualizada com sucesso.")
                            st.rerun()
                
                        except Exception as e:
                            st.error(f"Erro ao atualizar pergunta: {e}")           
            
            
            else:
                st.info("Nenhuma pergunta cadastrada.")
                   
        with t2:
            st.subheader("Serviços Avulsos (Tabela 2026)")
            with st.form("add_avulso"):
                st.text_input("Nome do Serviço", key="av_n")
                st.number_input("Valor (R$)", key="av_v")
                if st.form_submit_button("Adicionar Serviço"):
                    supabase.table("servicos_avulsos").insert({"servico": st.session_state.av_n, "valor": st.session_state.av_v}).execute()
                    st.rerun()
            
            res_av = supabase.table("servicos_avulsos").select("*").execute()
            if res_av.data:
                st.write("Lista de Serviços Cadastrados:")
                st.dataframe(pd.DataFrame(res_av.data)[['servico', 'valor']], use_container_width=True)
    
        with t3:
            st.subheader("Ajuste de Pesos de Esforço (Horas)")
            st.info("Aqui você altera quanto tempo cada item (Nota, Funcionário, etc) consome em cada regime.")
            res_pesos = supabase.table("pesos_esforco").select("*").execute()
            if res_pesos.data:
                df_pesos = pd.DataFrame(res_pesos.data)
                # Filtro por Regime
                reg_f = st.selectbox("Filtrar Regime:", ["Todos", "Simples", "Presumido", "Real", "Filial"])
                df_p_view = df_pesos if reg_f == "Todos" else df_pesos[df_pesos['regime'] == reg_f]
                st.dataframe(df_p_view[['regime', 'item', 'horas_esforco']], use_container_width=True)
                
                st.warning("Para editar esses valores, utilize o Table Editor do Supabase diretamente por enquanto (Segurança do Banco).")
    
        with t4:
            st.subheader("Custos Fixos (Visualização)")
            res_cf = supabase.table("configuracao_operacional").select("*").execute()
            if res_cf.data:
                st.dataframe(pd.DataFrame(res_cf.data)[['chave', 'valor']], use_container_width=True)
