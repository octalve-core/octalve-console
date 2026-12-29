"""Actual template editor and safe outbox operator readback, no raw send endpoint."""
import hashlib
import uuid
from copy import copy
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .console_views import SuperAdminSettings
from .mail_authority import validate_content,preview,TOKENS,presentation
from .mail_catalog import EVENTS,allowed_fields
from .mail_design import effective_copy
from .mail_defaults import DEFAULTS,ensure_templates
from .models import EmailTemplate,EmailTemplateRevision,ConsoleMailOutbox

def revision(template):
    return hashlib.sha256((str(template.pk)+":"+template.updated_at.isoformat()).encode()).hexdigest()

def serialize(template):
    subject,body=effective_copy(template)
    return {"id":template.pk,"key":template.key,"name":template.name,
            "category":template.category,"subject":subject,
            "body_text":body,"is_active":template.is_active,
            **presentation(template),
            "event_connected":EVENTS.get(template.key,("","","",False))[3],
            "variables":sorted(allowed_fields(template.key) or TOKENS),
            "is_system":template.is_system,"revision":revision(template),
            "created_at":template.created_at,"updated_at":template.updated_at}

def safe_payload(data,creating=False):
    allowed={"name","category","subject","body_text","is_active","heading","preheader","cta_label"}
    if not hasattr(data,"keys") or set(data)-allowed or (creating and not {"name","category","subject","body_text"}<=set(data)):
        raise ValueError("Only reviewed template fields are accepted.")
    out={}
    if "name" in data:
        if not isinstance(data["name"],str) or not 3<=len(data["name"].strip())<=100:
            raise ValueError("Enter a valid template name.")
        out["name"]=data["name"].strip()
    if "category" in data:
        if data["category"] not in dict(EmailTemplate.CATEGORY_CHOICES):
            raise ValueError("Choose an existing message category.")
        out["category"]=data["category"]
    for key in ("subject","body_text","heading","preheader","cta_label"):
        if key in data:out[key]=data[key]
    if "is_active" in data:
        if not isinstance(data["is_active"],bool):
            raise ValueError("Status must be a boolean.")
        out["is_active"]=data["is_active"]
    return out

def apply_content(template,values):
    fields={**presentation(template),**{k:v for k,v in values.items() if k in ("heading","preheader","cta_label")}}
    if template.is_system and "category" in values and values["category"]!=template.category:
        raise ValueError("System event categories cannot be changed.")
    subject,body=effective_copy(template)
    template.subject,template.body_text=subject,body
    validate_content(values.get("subject",subject),values.get("body_text",body),
                     key=template.key,**fields)
    for key,value in values.items():
        if key not in fields:
            setattr(template,key,value)
    template.metadata={**(template.metadata or {}),"presentation_v1":fields}
    template.body_html=""
    return template

def snapshot(obj):
    return {k:getattr(obj,k) for k in ("name","category","subject","body_text","is_active")} | presentation(obj)

class TemplateListView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def get(self,request):
    rows=EmailTemplate.objects.order_by("category","name","pk")[:200]
    return Response({"results":[serialize(x) for x in rows],
                     "total":EmailTemplate.objects.count(),
                     "truncated":EmailTemplate.objects.count()>200,
                     "variables":TOKENS,"missing_defaults":len(set(DEFAULTS)-set(EmailTemplate.objects.filter(key__in=DEFAULTS).values_list("key",flat=True)))},headers={"Cache-Control":"private, no-store"})
 def post(self,request):
    try:
        values=safe_payload(request.data,True)
        key=(slugify(values["name"])[:65] or "message")+"-"+uuid.uuid4().hex[:12]
        item=EmailTemplate(key=key,name=values["name"],category=values["category"],
                           subject=values["subject"],body_text=values["body_text"],is_active=False)
        apply_content(item,values)
    except (ValueError,TypeError,KeyError) as exc:
        return Response({"detail":str(exc)},status=400)
    with transaction.atomic():
        item.save()
        EmailTemplateRevision.objects.create(template=item,revision=1,actor=request.user,snapshot=snapshot(item))
    return Response(serialize(item),status=201)

class TemplateDetailView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def get(self,request,pk):
    return Response(serialize(get_object_or_404(EmailTemplate,pk=pk)),
                    headers={"Cache-Control":"private, no-store"})
 def patch(self,request,pk):
    if not hasattr(request.data,"keys") or "revision" not in request.data:
        return Response({"detail":"The current revision is required."},status=400)
    try:values=safe_payload({k:v for k,v in request.data.items() if k!="revision"})
    except (ValueError,TypeError) as exc:return Response({"detail":str(exc)},status=400)
    if not values:return Response({"detail":"Choose at least one change."},status=400)
    with transaction.atomic():
        obj=get_object_or_404(EmailTemplate.objects.select_for_update(),pk=pk)
        if request.data["revision"]!=revision(obj):
            return Response({"detail":"Template changed. Reload before saving."},status=409)
        try:apply_content(obj,values)
        except ValueError as exc:return Response({"detail":str(exc)},status=400)
        obj.save()
        latest=obj.revisions.order_by("-revision").first()
        EmailTemplateRevision.objects.create(template=obj,actor=request.user,
            revision=(latest.revision if latest else 0)+1,snapshot=snapshot(obj))
    return Response(serialize(obj),headers={"Cache-Control":"private, no-store"})

class TemplateDuplicateView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def post(self,request,pk):
    if request.data not in ({},None):
        return Response({"detail":"This action takes no custom fields."},status=400)
    source=get_object_or_404(EmailTemplate,pk=pk)
    with transaction.atomic():
        clone=EmailTemplate.objects.create(key=(slugify(source.name)[:60] or "template")+"-"+uuid.uuid4().hex[:12],
            name=(source.name+" copy")[:200],category=source.category,
            description=source.description,subject=source.subject,body_text=source.body_text,
            body_html="",is_active=False,is_system=False,metadata={"presentation_v1":presentation(source)})
        EmailTemplateRevision.objects.create(template=clone,revision=1,actor=request.user,
            snapshot={**snapshot(clone),"duplicated_from":source.pk})
    return Response(serialize(clone),status=201)

class TemplatePreviewView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def post(self,request,pk):
    obj=get_object_or_404(EmailTemplate,pk=pk)
    try:
        if request.data not in ({},None):
            obj=apply_content(copy(obj),safe_payload(request.data))
        return Response(preview(obj),headers={"Cache-Control":"private, no-store"})
    except (ValueError,TypeError) as exc:return Response({"detail":str(exc)},status=400)

class OutboxDashboardView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def get(self,request):
    total={key:ConsoleMailOutbox.objects.filter(status=key).count() for key in
           ("queued","processing","sent","needs_review","failed","suppressed")}
    rows=ConsoleMailOutbox.objects.order_by("-created_at")[:50]
    from .mail_runtime import enabled,configured_sender,_mail_settings
    from .brevo_transport import SenderRefused
    from providers.connection_vault import VaultUnavailable
    from django.db import DatabaseError
    try:
        ready=bool(enabled() and configured_sender(_mail_settings()["primary_sender"]))
    except (SenderRefused,VaultUnavailable,DatabaseError,KeyError):
        ready=False
    return Response({"counts":total,"results":[{
      "id":i.pk,"recipient":i.recipient,"subject":i.subject,"audience":i.audience,
      "status":i.status,"attempts":i.attempts,"provider":i.provider,
      "created_at":i.created_at,"sent_at":i.sent_at,
      "delivery_state":("delivered" if i.last_error_code=="delivery_delivered" else "suppressed" if i.status=="suppressed" else "accepted_unconfirmed" if i.status=="sent" else i.status),
    } for i in rows],"sender_ready":ready,"message":"Accepted messages are not confirmed delivery. Suppressed recipients are never retried."},
    headers={"Cache-Control":"private, no-store"})


class TemplateRevisionHistoryView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def get(self,request,pk):
    template=get_object_or_404(EmailTemplate,pk=pk)
    rows=template.revisions.order_by("-revision")[:30]
    return Response({"template_id":template.pk,"revisions":[{
      "id":item.pk,"revision":item.revision,"created_at":item.created_at,
      "actor_id":item.actor_id,"snapshot":item.snapshot,
    } for item in rows]},headers={"Cache-Control":"private, no-store"})

class NewTemplatePreviewView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def post(self,request):
    try:
        values=safe_payload(request.data,True)
        obj=EmailTemplate(key="custom_preview",name=values["name"],category=values["category"],
                          subject=values["subject"],body_text=values["body_text"])
        return Response(preview(apply_content(obj,values)),headers={"Cache-Control":"private, no-store"})
    except (ValueError,TypeError,KeyError) as exc:return Response({"detail":str(exc)},status=400)

class TemplateBootstrapView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def post(self,request):
    if request.data not in ({},None):
        return Response({"detail":"This action takes no custom fields."},status=400)
    with transaction.atomic():
        created=ensure_templates()
        for item in created:
            EmailTemplateRevision.objects.create(template=item,revision=1,actor=request.user,snapshot=snapshot(item))
    return Response({"created":len(created)},headers={"Cache-Control":"private, no-store"})

class TemplateActivateConnectedView(APIView):
 permission_classes=[IsAuthenticated,SuperAdminSettings]
 def post(self,request):
    if request.data!={"confirm":True}:
        return Response({"detail":"Confirm activation of connected event templates."},status=400)
    keys=[key for key,event in EVENTS.items() if event[3]]
    activated=[];skipped=[]
    with transaction.atomic():
        for obj in EmailTemplate.objects.select_for_update().filter(key__in=keys,is_system=True,is_active=False).order_by("pk"):
            try:apply_content(obj,{"is_active":True})
            except ValueError:
                skipped.append(obj.key);continue
            obj.save()
            latest=obj.revisions.order_by("-revision").first()
            EmailTemplateRevision.objects.create(template=obj,actor=request.user,
                revision=(latest.revision if latest else 0)+1,snapshot=snapshot(obj))
            activated.append(serialize(obj))
    return Response({"activated":activated,"skipped":skipped},headers={"Cache-Control":"private, no-store"})

class TemplateSelfTestView(APIView):
    permission_classes=[IsAuthenticated,SuperAdminSettings]
    def post(self,request,pk):
        if request.data!={"confirm":True}:
            return Response({"detail":"Confirm delivery to your verified account address."},status=400)
        from .mail_runtime import enabled, configured_sender, _mail_settings
        from .mail_test_send import queue_self_test,attempt_self_test
        from .brevo_transport import SenderRefused
        from providers.connection_vault import VaultUnavailable
        from django.db import DatabaseError
        try:
            sender=configured_sender(_mail_settings()["primary_sender"]) if enabled() else None
            if not sender:
                return Response({"detail":"Activate a verified live sender first."},status=409)
            message=queue_self_test(request.user,get_object_or_404(EmailTemplate,pk=pk))
            attempt_self_test(message,sender)
            message.refresh_from_db(fields=["status"])
        except ValueError as exc:
            return Response({"detail":str(exc)},status=400)
        except (SenderRefused,VaultUnavailable,DatabaseError,KeyError):
            return Response({"detail":"Delivery authority unavailable."},status=409)
        return Response({"id":message.pk,"status":message.status,"recipient":message.recipient},status=202)


def activate_new_sender_defaults(actor):
    """First authorized live sender: enable only untouched, connected system defaults.
    Existing operator edits and marketing subscriptions are never overridden.
    """
    from .mail_design import approved_default
    ensure_templates()
    activated=0
    with transaction.atomic():
        keys=[key for key,event in EVENTS.items() if event[3]]
        for item in EmailTemplate.objects.select_for_update().filter(key__in=keys,is_system=True,is_active=False).exclude(category="marketing").order_by("pk"):
            latest=item.revisions.order_by("-revision").first()
            if latest and latest.revision>1:
                continue
            if item.key in ("hosting_suspended","hosting_restored","hosting_cancellation_notice","hosting_termination_notice"):
                baseline=DEFAULTS.get(item.key)
                if not baseline or item.subject!=baseline[2] or item.body_text!="Hello {{customer.first_name}},\n\n"+baseline[3]:
                    continue
            elif not approved_default(item):
                continue
            try:
                apply_content(item,{"is_active":True})
            except ValueError:
                continue
            item.save()
            EmailTemplateRevision.objects.create(template=item,actor=actor,
                revision=(latest.revision if latest else 0)+1,snapshot=snapshot(item))
            activated+=1
    return activated
