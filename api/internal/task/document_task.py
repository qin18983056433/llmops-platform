#!/usr/bin/env python
# -*- coding: utf-8 -*-
from uuid import UUID

from celery import shared_task


@shared_task
def build_documents(document_ids: list[UUID]) -> None:
    """根据传递的文档id列表，构建文档"""
    from app.http.module import injector
    from internal.service.indexing_service import IndexingService

    indexing_service = injector.get(IndexingService)
    from internal.model import Document
    from internal.lib.workspace_context import workspace_scope
    for document_id in document_ids:
        document = indexing_service.get(Document, document_id)
        if document:
            with workspace_scope(document.account_id):
                indexing_service.build_documents([document_id])


@shared_task
def update_document_enabled(document_id: UUID) -> None:
    """根据传递的文档id修改文档的状态"""
    from app.http.module import injector
    from internal.service.indexing_service import IndexingService

    indexing_service = injector.get(IndexingService)
    from internal.model import Document
    from internal.lib.workspace_context import workspace_scope
    document = indexing_service.get(Document, document_id)
    if document:
        with workspace_scope(document.account_id):
            indexing_service.update_document_enabled(document_id)


@shared_task
def delete_document(dataset_id: UUID, document_id: UUID) -> None:
    """根据传递的文档id+知识库id清除文档记录"""
    from app.http.module import injector
    from internal.service.indexing_service import IndexingService

    indexing_service = injector.get(IndexingService)
    from internal.model import Dataset
    from internal.lib.workspace_context import workspace_scope
    dataset = indexing_service.get(Dataset, dataset_id)
    if dataset:
        with workspace_scope(dataset.account_id):
            indexing_service.delete_document(dataset_id, document_id)
    else:
        # Vector and segment cleanup does not invoke models and must still run
        # when the parent dataset was removed before this task started.
        indexing_service.delete_document(dataset_id, document_id)
