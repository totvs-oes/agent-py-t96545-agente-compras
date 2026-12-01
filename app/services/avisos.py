import base64
from email.message import EmailMessage
from app.schemas.cotacoes import AnexoEmail, AvisoEmail

def aviso_da_mensagem(msg: EmailMessage) -> AvisoEmail:
    texto = msg.get_body(preferencelist=("plain"))
    return AvisoEmail(
        para=[str(msg["To"])],
        assunto=str(msg["Subject"]),
        corpo=texto.get_content() if texto is not None else "",
        pode_enviar=not str(msg["To"]).endswith("@invalido"),
        anexos=[
            AnexoEmail(
                nome=a.get_filename() or "anexo",
                tipo=a.get_content_type(),
                conteudo_base64=base64.b64encode(a.get_payload(decode=True)).decode())
            for a in msg.iter_attachments()
        ],
    )