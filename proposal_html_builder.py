import os
from datetime import datetime
from jinja2 import Template
from weasyprint import HTML
from num2words import num2words
from PIL import Image
from markupsafe import Markup, escape

ASSETS_DIR = "assets_proposta_v2"

ASSETS_EMAIL_DIR = "assets_proposta_email"


def preparar_assets_email(
    origem=ASSETS_DIR,
    destino=ASSETS_EMAIL_DIR,
    largura=1280,
    qualidade=72
):
    os.makedirs(destino, exist_ok=True)

    for n in range(1, 16):
        entrada = os.path.join(origem, f"{n}.png")
        saida = os.path.join(destino, f"{n}.jpg")

        if not os.path.exists(entrada):
            continue

        img = Image.open(entrada).convert("RGB")

        w, h = img.size
        nova_altura = int((largura / w) * h)

        img = img.resize((largura, nova_altura))

        img.save(
            saida,
            "JPEG",
            quality=qualidade,
            optimize=True,
            progressive=True
        )

    return destino

def formatar_moeda_pdf(valor):
    try:
        valor = float(valor or 0)
    except Exception:
        valor = 0
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def limpar_nome_arquivo(nome):
    nome = str(nome or "proposta").strip()
    nome = "".join(c for c in nome if c.isalnum() or c in (" ", "_", "-"))
    return nome.replace(" ", "_") or "proposta"



def formatar_resposta_questionario(pergunta, resposta):
    """
    Formata respostas especiais antes de enviá-las ao HTML da proposta.

    O detalhamento das filiais é transformado em texto legível
    e os valores internos de precificação não são exibidos.
    """
    pergunta_texto = str(pergunta or "").strip().lower()

    if (
        pergunta_texto == "detalhamento das filiais"
        and isinstance(resposta, dict)
    ):
        filiais = resposta.get("filiais") or []

        if not filiais:
            return Markup("Nenhuma filial informada.")

        blocos = []

        for filial in filiais:
            numero = escape(filial.get("numero", "-"))
            possui_movimento = escape(
                filial.get("possui_movimento") or "Não informado"
            )
            responsabilidade = escape(
                filial.get("responsabilidade_escrita") or "Não informado"
            )

            blocos.append(
                Markup(
                    f"""
                    <div class="filial-detalhe">
                        <strong>Filial {numero}</strong><br>
                        Possui movimento: {possui_movimento}<br>
                        Contabilidade sob responsabilidade da Escrita: {responsabilidade}
                    </div>
                    """
                )
            )

        return Markup("").join(blocos)

    if resposta is None:
        return Markup("Não informado")

    return Markup(str(escape(resposta)))


def preparar_respostas_questionario(respostas_cliente):
    respostas_formatadas = []

    for pergunta, resposta in (respostas_cliente or {}).items():
        respostas_formatadas.append({
            "pergunta": pergunta,
            "resposta_html": formatar_resposta_questionario(
                pergunta,
                resposta,
            ),
        })

    return respostas_formatadas


def gerar_pdf_proposta_html(
    nome_empresa,
    plano,
    valor_mensal,
    servicos_contratados,
    respostas_cliente=None,

    cnpj="",
    responsavel="",
    email="",
    telefone="",

    faturamento_medio=0,
    regime="",
    segmento="",
    tabela_base="",
    preco_base_inicial=0,
    total_acrescimos=0,

    output_dir="propostas_geradas",
    versao="alta",
    tipo_servico=None
):
    os.makedirs(output_dir, exist_ok=True)

    if versao == "email":
        assets_usados = preparar_assets_email()
        extensao_img = "jpg"
        sufixo = "email"
    else:
        assets_usados = ASSETS_DIR
        extensao_img = "png"
        sufixo = "alta"
    
    respostas_cliente = respostas_cliente or {}
    respostas_formatadas = preparar_respostas_questionario(respostas_cliente)
    servicos_contratados = servicos_contratados or ["Contábil", "Fiscal", "Pessoal", "Societário"]

    valor_formatado = formatar_moeda_pdf(valor_mensal)
    faturamento_formatado = formatar_moeda_pdf(faturamento_medio)
    preco_base_formatado = formatar_moeda_pdf(preco_base_inicial)
    acrescimos_formatado = formatar_moeda_pdf(total_acrescimos)
    valor_extenso = num2words(
        float(valor_mensal),
        lang='pt_BR',
        to='currency'
    )
    
    valor_extenso = valor_extenso.capitalize()
    servicos_texto = ", ".join(servicos_contratados).lower()

    html_template = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">

<style>
    @page {
        size: 1600px 900px;
        margin: 0;
    }

    * {
        box-sizing: border-box;
    }

    body {
        margin: 0;
        padding: 0;
        font-family: Arial, sans-serif;
    }

    .slide {
        width: 1600px;
        height: 900px;
        position: relative;
        page-break-after: always;
        overflow: hidden;
    }

    .slide-bg {
        position: absolute;
        inset: 0;
        width: 1600px;
        height: 900px;
        object-fit: cover;
        z-index: 1;
    }

    .empresa-slide-1 {
        position: absolute;
        z-index: 3;
    
        left: 470px;
        top: 708px;
        
        width: 660px;
        height: 62px;
    
        display: flex;
        align-items: center;
        justify-content: center;
    
        color: #ffffff;
    
        font-size: 30px;
        font-weight: 600;
        letter-spacing: 0.4px;
    
        text-align: center;
    }

    .preco-cover {
        position: absolute;
        z-index: 2;
        left: 185px;
        top: 165px;
        width: 1230px;
        height: 560px;
        background: #ffffff;
        border-radius: 34px;
    }

    .preco-titulo {
        position: absolute;
        z-index: 3;
        left: 230px;
        top: 230px;
        width: 1140px;
        text-align: center;
        color: #b19745;
        font-size: 64px;
        line-height: 1.05;
        font-weight: 800;
        font-style: italic;
    }

    .preco-servicos {
        position: absolute;
        z-index: 3;
        left: 330px;
        top: 340px;
        width: 940px;
        text-align: center;
        color: #a78b3a;
        font-size: 28px;
        line-height: 1.2;
        font-weight: 400;
    }

    .preco-valor {
        position: absolute;
        z-index: 3;
        left: 260px;
        top: 410px;
        width: 1080px;
        text-align: center;
        color: #06192c;
        font-size: 86px;
        line-height: 1.05;
        font-weight: 900;
    }

    .preco-extenso {
        position: absolute;
        z-index: 3;
    
        left: 200px;
        top: 500px;
    
        width: 1200px;
    
        text-align: center;
    
        color: #06192c;
    
        font-size: 34px;
        line-height: 1.15;
    
        font-weight: 600;
        font-style: italic;
    }

    .preco-nota {
        position: absolute;
        z-index: 3;
        left: 305px;
        top: 620px;
        width: 990px;
        text-align: center;
        color: #06192c;
        font-size: 24px;
        line-height: 1.25;
        font-weight: 400;
    }

    .preco-validade {
        position: absolute;
        z-index: 3;
        left: 400px;
        top: 740px;
        width: 800px;
        text-align: center;
        color: #06192c;
        font-size: 24px;
        line-height: 1.2;
        font-weight: 400;
    }

    .anexo {
        width: 1600px;
        min-height: 900px;
        padding: 70px 95px;
        page-break-after: always;
        background: #ffffff;
        color: #0b1f35;
        font-family: Arial, sans-serif;
    }

    .anexo h1 {
        font-size: 38px;
        margin: 0 0 30px 0;
        color: #0b1f35;
    }

    .anexo-meta {
        font-size: 20px;
        margin-bottom: 35px;
        line-height: 1.45;
    }

    .qa {
        margin-bottom: 18px;
        page-break-inside: avoid;
    }

    .pergunta {
        font-size: 18px;
        font-weight: 700;
        margin-bottom: 4px;
    }

    .resposta {
        font-size: 18px;
        color: #333333;
        line-height: 1.45;
    }

    .filial-detalhe {
        margin-top: 8px;
        margin-bottom: 14px;
        padding-left: 16px;
        border-left: 4px solid #b19745;
    }
</style>
</head>

<body>

    {% for n in slides %}
        <section class="slide">
            <img class="slide-bg" src="{{ assets_dir }}/{{ n }}.{{ extensao_img }}">

            {% if n == 1 %}
                <div class="empresa-slide-1">{{ nome_empresa }}</div>
            {% endif %}

            {% if n == 12 %}
                <div class="preco-cover"></div>

                <div class="preco-titulo">
                    Honorários mensais para:
                </div>

                <div class="preco-servicos">
                    {{ servicos_texto }}.
                </div>

                <div class="preco-valor">
                    {{ valor_formatado }}
                </div>

                <div class="preco-extenso">
                    ({{ valor_extenso }})
                </div>
                
                <div class="preco-nota">
                    Além disso, será cobrado um honorário adicional em dezembro, no valor dos honorários vigentes,
                    destinado à entrega das obrigações federais, estaduais, municipais e trabalhistas.
                </div>

                <div class="preco-validade">
                    * Proposta válida por 10 dias
                </div>
            {% endif %}
        </section>
    {% endfor %}

    {% if tipo_servico %}
    <section class="anexo">
        <h1>Escopo exclusivo — {{ tipo_servico }}</h1>
        {% if tipo_servico == 'Fiscal' %}
        <p>Escrituração fiscal, apuração de tributos e obrigações acessórias fiscais aplicáveis, conforme informações fornecidas e escopo contratado.</p>
        {% else %}
        <p>Processamento da folha de pagamento, pró-labore, admissões, desligamentos, férias, encargos e obrigações trabalhistas aplicáveis, conforme escopo contratado.</p>
        {% endif %}
        <p>Outros serviços contábeis não estão incluídos nesta proposta.</p>
    </section>
    {% endif %}
    <section class="anexo">
        <h1>Anexo — Dados da Proposta</h1>
    
        <div class="anexo-meta">
            <strong>Empresa:</strong> {{ nome_empresa }}<br>
            <strong>CNPJ:</strong> {{ cnpj or "Não informado" }}<br>
            <strong>Responsável / Contato:</strong> {{ responsavel or "Não informado" }}<br>
            <strong>E-mail:</strong> {{ email or "Não informado" }}<br>
            <strong>Telefone / WhatsApp:</strong> {{ telefone or "Não informado" }}<br>
            <strong>Segmento:</strong> {{ segmento }}<br>
            <strong>Regime Tributário:</strong> {{ regime }}<br>
            <strong>Faturamento Informado:</strong> {{ faturamento_formatado }}<br>
            <strong>Serviços Prestados:</strong> {{ servicos_texto }}<br>
            <strong>Valor Final da Proposta:</strong> {{ valor_formatado }}<br>
            <strong>Data de geração:</strong> {{ data_geracao }}
        </div>
    
        <h1 style="margin-top: 50px;">
            Respostas do Questionário
        </h1>

        {% for item in respostas_formatadas %}
            <div class="qa">
                <div class="pergunta">{{ item.pergunta }}</div>
                <div class="resposta">{{ item.resposta_html|safe }}</div>
            </div>
        {% endfor %}
    </section>

</body>
</html>
"""

    template = Template(html_template, autoescape=bool(tipo_servico))

    html_final = template.render(
        slides=[1,2,3,4,5,6,7,12] if tipo_servico else range(1,16),
        tipo_servico=tipo_servico,
        assets_dir=assets_usados,
        extensao_img=extensao_img,
        nome_empresa=nome_empresa or "Nome da empresa",
        cnpj=cnpj or "",
        responsavel=responsavel or "",
        email=email or "",
        telefone=telefone or "",

        plano=plano or "",
        valor_formatado=valor_formatado,
        valor_extenso=valor_extenso,
        servicos_texto=servicos_texto,
        segmento=segmento,
        regime=regime,
        faturamento_formatado=faturamento_formatado,
        tabela_base=tabela_base,
        preco_base_formatado=preco_base_formatado,
        acrescimos_formatado=acrescimos_formatado,
        respostas_formatadas=respostas_formatadas,
        data_geracao=datetime.now().strftime("%d/%m/%Y %H:%M"),
    )

    nome_limpo = limpar_nome_arquivo(nome_empresa)
    caminho_pdf = os.path.join(output_dir, f"proposta_{nome_limpo}_{sufixo}.pdf")

    HTML(string=html_final, base_url=".").write_pdf(caminho_pdf)

    return caminho_pdf
