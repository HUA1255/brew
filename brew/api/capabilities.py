"""Configuration-only capability discovery. Never probe upstreams here."""

from fastapi import APIRouter, Request, Response

from brew import __version__
from brew.api.schemas import Capability, CollectionRequirement, NodeManifest, SearchStage
from brew.config import Settings
from brew.destinations import HEADER_SCHEMAS, advertised

router = APIRouter()
PLATFORMS = ["xiaohongshu", "wechat", "x"]


@router.get(
    "/capabilities",
    response_model_exclude_none=True,
    responses={
        200: {
            "headers": {
                **HEADER_SCHEMAS,
                "X-Node-Access-Mode": {
                    "description": "Active business access mode, independent of credentials sent.",
                    "required": True,
                    "schema": {
                        "type": "string",
                        "enum": ["token", "local", "trusted_network"],
                    },
                },
            },
        },
    },
)
def capabilities(request: Request, response: Response) -> NodeManifest:
    settings: Settings = request.app.state.settings
    response.headers["X-Node-Access-Mode"] = settings.access_mode
    response.headers.update(advertised(settings))
    return NodeManifest(
        document="node.manifest",
        protocol=1,
        instance_id=request.app.state.store.instance_id,
        product="brew",
        product_version=__version__,
        revision=1,
        capabilities=[
            Capability(
                id="link.resolve", major=1, binding="brew.resolve.v1",
                accepts=["link.url"], produces=["link.metadata", "media.direct"],
                execution="sync", platforms=PLATFORMS,
                data_use=["external_site"], ready=True,
            ),
            Capability(
                id="content.collect", major=1, binding="brew.collect.v1",
                accepts=["link.url"], produces=["article.md", "collection.ref"],
                execution="job", platforms=PLATFORMS,
                data_use=["external_site"], ready=True,
            ),
            Capability(
                id="text.summarize", major=1, binding="brew.summary.v1",
                accepts=["transcript.md", "article.md", "ocr.txt"],
                produces=["summary.md"], execution="job",
                data_use=["external_text_model"], ready=settings.summary_configured,
            ),
            Capability(
                id="image.read", major=1, binding="brew.read_images.v1",
                accepts=["collection.ref"], produces=["ocr.txt", "image.report"],
                execution="job", data_use=["external_vision_model"],
                requires=[CollectionRequirement(
                    capability="content.collect", placement="same_instance"
                )],
                ready=settings.vision_configured,
            ),
            Capability(
                id="research.essay", major=1, binding="brew.essay.v1",
                accepts=["essay.prompt", "essay.avoid_titles"],
                produces=["essay.md", "references.json"], execution="job",
                search=SearchStage(
                    accepts=["search.query"], produces=["link.url"],
                    ready=settings.search_configured,
                ),
                data_use=["external_search", "external_site", "external_text_model"],
                ready=settings.summary_configured and settings.search_configured,
            ),
        ],
    )
