import tempfile
import math
import json
from numbers import Real
import re
import streamlit as st
import pandas as pd
from proposal_html_builder import gerar_pdf_proposta_html
from utils import upload_pdf_proposta_para_drive

TIPOS = {'Fiscal': 'Fiscal', 'Folha de Pagamento': 'Pessoal'}

def limpar_json(valor):
    """Normaliza ausências do pandas e números não finitos para JSON."""
    if isinstance(valor, dict):
        return {k: limpar_json(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [limpar_json(v) for v in valor]
    if valor is None or valor is pd.NA or valor is pd.NaT:
        return None
    if isinstance(valor, Real) and not math.isfinite(valor):
        return None
    if hasattr(valor, 'item'):
        return limpar_json(valor.item())
    return valor


def tabela_respostas(respostas):
    linhas = []
    for k, v in (limpar_json(respostas) or {}).items():
        if v is None:
            texto = 'Não informado'
        elif '(R$)' in k and isinstance(v, Real):
            texto = 'R$ ' + f'{v:,.2f}'.translate(str.maketrans(',.', '.,'))
        else:
            texto = str(v)
        linhas.append({'Pergunta': k, 'Resposta': texto})
    return pd.DataFrame(linhas, columns=['Pergunta', 'Resposta'])


def formulario_servico(supabase, tipo):
    st.image('Logo Escrita.png', width=200)
    st.title(f'Solicitação de orçamento — {tipo}')
    with st.form('form_servico_'+tipo):
        empresa = st.text_input('Nome da empresa')
        cnpj = st.text_input('CNPJ'+(' (opcional)' if tipo == 'Fiscal' else ''))
        atividade = st.text_area('Breve descrição das atividades')
        responsavel = st.text_input('Nome do responsável')
        email = st.text_input('E-mail')
        telefone = st.text_input('Telefone / WhatsApp')
        respostas = {}
        def quantidade(label):
            respostas[label] = st.number_input(label, min_value=0, step=1)
        def simnao(label):
            respostas[label] = st.selectbox(label, ['Não informado', 'Sim', 'Não'])
        regime = 'Não informado'
        faturamento = 0.0
        uf = None
        if tipo == 'Fiscal':
            regime = st.selectbox('Forma de tributação', ['Não informado','Simples','Presumido','Real','Outros'])
            faturamento = st.number_input('Faturamento mensal (R$)', min_value=0.0, step=100.0)
            uf = st.selectbox('UF', ['AC','AL','AP','AM','BA','CE','DF','ES','GO','MA','MT','MS','MG','PA','PB','PR','PE','PI','RJ','RN','RS','RO','RR','SC','SP','SE','TO'], index=None)
            respostas.update({'Forma de tributação': regime, 'Faturamento mensal (R$)': faturamento, 'UF': uf})
            simnao('Tem regime especial?')
            for label in ['Quantidade mensal de notas de entrada','Quantidade mensal de notas de saída','Quantidade mensal de notas de serviços tomados']:
                quantidade(label)
            simnao('Tem ST?')
            simnao('Tem funcionários na filial?')
            simnao('A folha será de responsabilidade da Escrita Contabilidade?')
            quantidade('Quantidade de funcionários')
        else:
            for label in ['Quantidade de colaboradores','Quantidade de colaboradores com variáveis na folha','Quantidade de pró-labores','Média mensal de admissões','Média mensal de desligamentos']:
                quantidade(label)
            for label in ['Existe pagamento de comissão, gorjetas ou taxas de serviços?','Existe alocação de mão de obra por CNO?','Existe sistema de ponto eletrônico?']:
                simnao(label)
            respostas['Quais sindicatos se aplicam?'] = st.text_input('Quais sindicatos se aplicam?')
            quantidade('Quantidade de RPA')
        enviar = st.form_submit_button('Enviar solicitação')
    if not enviar:
        return
    cnpj = re.sub(r'\D','',cnpj)
    if not empresa.strip() or not atividade.strip() or not responsavel.strip() or not (email.strip() or telefone.strip()) or (tipo == 'Folha de Pagamento' and len(cnpj)!=14) or (cnpj and len(cnpj)!=14) or (tipo=='Fiscal' and not uf):
        st.warning('Confira empresa, atividade, responsável, contato, CNPJ e UF quando aplicáveis.')
        return
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email.strip()):
        st.warning('Informe um e-mail válido.'); return
    if tipo != 'Fiscal' and respostas['Quantidade de colaboradores com variáveis na folha'] > respostas['Quantidade de colaboradores']:
        st.warning('A quantidade com variáveis não pode superar o total de colaboradores.'); return
    obj = dict(nome_empresa=empresa.strip(), cnpj=cnpj or None, responsavel=responsavel.strip(), email=email.strip(), telefone=telefone.strip(), whatsapp=telefone.strip(), regime=regime, segmento='Não informado', faturamento_medio=faturamento, descricao_atividades=atividade, respostas_segmento=respostas, tipo_servico=tipo, ativo=True, status='Novo')
    if uf: obj['uf']=uf
    try:
        # Inserção independente: nunca atualiza solicitações anteriores por CNPJ.
        supabase.table('leads_externos').insert(obj).execute()
        st.success('Solicitação recebida. Nossa equipe entrará em contato.')
        st.stop()
    except Exception:
        st.error('Não foi possível registrar a solicitação. Entre em contato com a Escrita.')


def proposta_manual(supabase, lead):
    if not st.session_state.get('autenticado'):
        st.stop()
    lead = limpar_json(lead)
    tipo = lead['tipo_servico']
    st.title(f'Proposta comercial — {tipo}')
    st.write(lead.get('nome_empresa',''))
    respostas = lead.get('respostas_segmento') or {}
    st.write('Atividade:', lead.get('descricao_atividades') or '')
    st.dataframe(tabela_respostas(respostas), hide_index=True, use_container_width=True)
    lid = lead['id']
    try:
        existentes = supabase.table('orcamentos').select('*').eq('lead_id',lid).eq('ativo',True).order('id',desc=True).execute().data or []
    except Exception as exc:
        st.error(f'Erro ao consultar orçamentos: {exc}'); return
    opcoes = {str(x['id']): x for x in existentes if (x.get('proposta_json') or {}).get('tipo_servico') == tipo}
    escolha = st.selectbox('Orçamento', ['Novo']+list(opcoes), key=f'manual_orc_{lid}')
    anterior = opcoes.get(escolha,{})
    valor = st.number_input('Honorário mensal (R$)', min_value=0.0, value=float(anterior.get('valor_final') or 0), step=50.0, key=f'manual_val_{lid}_{escolha}')
    if st.button('Gerar PDF e salvar proposta', key=f'manual_gerar_{lid}'):
        if valor <= 0:
            st.warning('Informe um honorário maior que zero.'); return
        servicos = [TIPOS[tipo]]
        dados = dict(lead_id=lid, cliente=lead.get('nome_empresa'), cnpj=lead.get('cnpj'), responsavel=lead.get('responsavel'), email=lead.get('email'), telefone=lead.get('telefone') or lead.get('whatsapp'), segmento=lead.get('segmento') or 'Não informado', regime=lead.get('regime') or 'Não informado', plano='Manual', valor_calculado=valor, valor_final=valor, servicos_contratados=servicos, respostas_formulario=respostas, ativo=True)
        dados['proposta_json'] = {**dados, 'tipo_servico':tipo, 'descricao_atividades':lead.get('descricao_atividades'), 'faturamento_medio':lead.get('faturamento_medio') or 0}
        try:
            dados = limpar_json(dados)
            json.dumps(dados, allow_nan=False)
            with tempfile.TemporaryDirectory() as pasta:
                pdf = gerar_pdf_proposta_html(nome_empresa=dados['cliente'], plano='Manual', valor_mensal=valor, servicos_contratados=servicos, respostas_cliente=respostas, cnpj=dados['cnpj'], responsavel=dados['responsavel'], email=dados['email'], telefone=dados['telefone'], regime=dados['regime'], segmento=dados['segmento'], faturamento_medio=lead.get('faturamento_medio') or 0, output_dir=pasta, versao='email', tipo_servico=tipo)
                with open(pdf,'rb') as f: conteudo=f.read()
                # Reutiliza a proposta recém-criada em caso de falha parcial.
                chave=f'manual_salvo_{lid}_{escolha}'
                oid=anterior.get('id') or st.session_state.get(chave)
                if oid:
                    supabase.table('orcamentos').update(dados).eq('id',oid).eq('lead_id',lid).execute()
                else:
                    oid=supabase.table('orcamentos').insert({**dados,'status':'Em aberto'}).execute().data[0]['id']
                    st.session_state[chave]=oid
                hist=dict(orcamento_id=oid, cliente=dados['cliente'], segmento=dados['segmento'], valor_total=valor, lead_id=lid, responsavel=dados['responsavel'], descricao_atividades=lead.get('descricao_atividades'), faturamento_medio=lead.get('faturamento_medio') or 0, regime=dados['regime'], tipo_servico=tipo, ativo=True)
                hist = limpar_json(hist)
                json.dumps(hist, allow_nan=False)
                h=supabase.table('historico_vendas').select('id').eq('orcamento_id',oid).limit(1).execute().data
                if h: supabase.table('historico_vendas').update(hist).eq('id',h[0]['id']).execute()
                else: supabase.table('historico_vendas').insert({**hist,'status_comercial':'Em aberto'}).execute()
                st.session_state[f'manual_pdf_{lid}']=(oid,conteudo)
                try:
                    info=upload_pdf_proposta_para_drive(pdf,dados['cliente'],oid,st.secrets['drive_propostas_folder_id'])
                    supabase.table('orcamentos').update({k:info[k] for k in ['pdf_nome','pdf_drive_file_id','pdf_drive_link']}).eq('id',oid).execute()
                except Exception as exc: st.warning(f'Proposta salva; envio ao Drive pendente: {exc}')
                st.success(f'Proposta nº {oid} salva e integrada ao pipeline.')
        except Exception as exc:
            st.error(f'Não foi possível concluir a operação: {exc}')
    if f'manual_pdf_{lid}' in st.session_state:
        oid,conteudo=st.session_state[f'manual_pdf_{lid}']
        st.download_button('Baixar proposta PDF',conteudo,file_name=f'proposta_{oid}.pdf',mime='application/pdf')
