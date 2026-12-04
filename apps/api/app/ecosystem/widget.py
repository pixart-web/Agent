"""Kiko Embedded widget: a small support bubble for client websites built by Pixart. Visitors
can only send a message, which becomes a support ticket (channel "embedded"); they never talk
to the agents directly and never see workspace data. Each widget has a public key and a list
of allowed origins (checked against the browser's Origin header)."""

import secrets
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import Actor, AutopilotConflict, AutopilotNotFound, require_manager
from app.business.support import SupportService
from app.models.ecosystem import WidgetToken


def _origin(value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise AutopilotConflict("Use full origins, for example https://cliente.pt")
    return f"{parsed.scheme}://{parsed.netloc}".lower()


class WidgetService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_widgets(self, actor: Actor) -> list[WidgetToken]:
        return list(
            self.session.scalars(
                select(WidgetToken)
                .where(WidgetToken.workspace_id == actor.workspace_id)
                .order_by(WidgetToken.created_at)
            )
        )

    def create(
        self, actor: Actor, name: str, origins: list[str], greeting: str, color: str
    ) -> WidgetToken:
        require_manager(actor)
        allowed = sorted({_origin(o) for o in origins if o.strip()})
        if not allowed:
            raise AutopilotConflict("Add at least one website origin")
        widget = WidgetToken(
            workspace_id=actor.workspace_id,
            name=name,
            public_key=f"kw_{secrets.token_urlsafe(18)}",
            allowed_origins=allowed,
            greeting=greeting or "Olá! Em que podemos ajudar?",
            color=color,
            created_by_user_id=actor.user_id,
        )
        self.session.add(widget)
        self.session.commit()
        return widget

    def _widget(self, actor: Actor, widget_id: UUID) -> WidgetToken:
        widget = self.session.get(WidgetToken, widget_id)
        if widget is None or widget.workspace_id != actor.workspace_id:
            raise AutopilotNotFound("Widget was not found")
        return widget

    def update(self, actor: Actor, widget_id: UUID, values: dict[str, object]) -> WidgetToken:
        require_manager(actor)
        widget = self._widget(actor, widget_id)
        if "allowed_origins" in values:
            values["allowed_origins"] = sorted(
                {_origin(str(o)) for o in values["allowed_origins"] or []}
            )  # type: ignore[union-attr]
        for key, value in values.items():
            setattr(widget, key, value)
        self.session.commit()
        return widget

    def delete(self, actor: Actor, widget_id: UUID) -> None:
        require_manager(actor)
        self.session.delete(self._widget(actor, widget_id))
        self.session.commit()

    # --- public -------------------------------------------------------------------------

    def public(self, public_key: str, origin: str | None) -> WidgetToken:
        widget = self.session.scalar(
            select(WidgetToken).where(WidgetToken.public_key == public_key)
        )
        if widget is None or not widget.active:
            raise AutopilotNotFound("Widget was not found")
        try:
            normalized = _origin(origin or "")
        except AutopilotConflict as error:
            raise AutopilotNotFound("Widget was not found") from error
        if normalized not in widget.allowed_origins:
            raise AutopilotNotFound("Widget was not found")
        return widget

    def receive(
        self, public_key: str, origin: str | None, name: str, email: str, message: str, page: str
    ) -> int:
        widget = self.public(public_key, origin)
        ticket = SupportService(self.session).open_ticket(
            widget.workspace_id,
            subject=f"Mensagem do site ({widget.name}) — {name or email}",
            body=f"{message}\n\n— {name} <{email}>\nPágina: {page[:500]}",
            channel="embedded",
            requester=email,
            external_ref=f"widget:{widget.id}:{email.lower()}",
        )
        widget.messages_received += 1
        self.session.commit()
        return ticket.number


WIDGET_JS = r"""(function(){
var s=document.currentScript,k=s&&s.getAttribute('data-key'),api=s&&s.src.replace(/\/widget\.js.*$/,'');
if(!k||!api)return;
fetch(api+'/'+encodeURIComponent(k)+'/config').then(function(r){return r.ok?r.json():null}).then(function(c){
if(!c)return;var b=document.createElement('button');b.type='button';b.setAttribute('aria-label','Contactar');
b.textContent='💬';b.style.cssText='position:fixed;right:20px;bottom:20px;width:56px;height:56px;border-radius:50%;border:0;color:#fff;font-size:24px;cursor:pointer;z-index:2147483646;box-shadow:0 4px 16px rgba(0,0,0,.2);background:'+c.color;
var p=document.createElement('form');p.style.cssText='position:fixed;right:20px;bottom:88px;width:300px;max-width:calc(100vw - 40px);background:#fff;color:#111;border-radius:12px;padding:16px;font:14px system-ui,sans-serif;box-shadow:0 8px 32px rgba(0,0,0,.2);z-index:2147483647;display:none';
function f(t,n,ty){var l=document.createElement('label');l.style.cssText='display:block;margin-top:8px';l.textContent=t;var i=document.createElement(ty==='area'?'textarea':'input');if(ty!=='area')i.type=ty;i.name=n;i.required=true;i.maxLength=n==='message'?4000:200;i.style.cssText='display:block;width:100%;box-sizing:border-box;margin-top:4px;padding:8px;border:1px solid #ccc;border-radius:6px;font:inherit';if(ty==='area')i.rows=4;l.appendChild(i);return l}
var h=document.createElement('p');h.style.margin='0';h.textContent=c.greeting;p.appendChild(h);
p.appendChild(f('Nome','name','text'));p.appendChild(f('Email','email','email'));p.appendChild(f('Mensagem','message','area'));
var go=document.createElement('button');go.type='submit';go.textContent='Enviar';go.style.cssText='margin-top:12px;width:100%;padding:10px;border:0;border-radius:6px;color:#fff;cursor:pointer;background:'+c.color;p.appendChild(go);
var st=document.createElement('p');st.setAttribute('role','status');st.style.cssText='margin:8px 0 0;font-size:13px';p.appendChild(st);
b.onclick=function(){p.style.display=p.style.display==='none'?'block':'none'};
p.onsubmit=function(e){e.preventDefault();go.disabled=true;st.textContent='A enviar…';
fetch(api+'/'+encodeURIComponent(k)+'/messages',{method:'POST',headers:{'Content-Type':'text/plain'},body:JSON.stringify({name:p.name.value,email:p.email.value,message:p.message.value,page:location.href})})
.then(function(r){if(!r.ok)throw 0;p.reset();st.textContent='Obrigado! Respondemos em breve.'}).catch(function(){st.textContent='Não foi possível enviar. Tente mais tarde.'}).finally(function(){go.disabled=false})};
document.body.appendChild(p);document.body.appendChild(b)})})();
"""
