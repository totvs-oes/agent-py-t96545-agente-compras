import base64
from email.message import EmailMessage
from app.schemas.cotacoes import AnexoEmail, AvisoEmail
from html import escape

def aviso_da_mensagem(msg: EmailMessage) -> AvisoEmail:
    texto = msg.get_body(preferencelist=("plain",))
    html = msg.get_body(preferencelist=("html",))
    corpo = texto.get_content() if texto is not None else ""
    return AvisoEmail(
        para=str(msg["To"]),
        assunto=str(msg["Subject"]),
        corpo=corpo,
                corpo_html=html.get_content() if html is not None else f'<pre style="white-space:pre-wrap">{escape(corpo)}</pre>',
        pode_enviar=not str(msg["To"]).endswith("@invalido"),
        anexos=[
            AnexoEmail(
                nome=a.get_filename() or "anexo",
                tipo=a.get_content_type(),
                conteudo_base64=base64.b64encode(a.get_payload(decode=True)).decode())
            for a in msg.iter_attachments()
        ],
    )