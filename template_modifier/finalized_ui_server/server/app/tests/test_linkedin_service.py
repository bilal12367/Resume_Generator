import asyncio, pytest, json
from app.services.linkedin_service import LinkedInService

@pytest.fixture
def anyio_backend():
    return "asyncio"

@pytest.mark.anyio
async def test_search_jobs():
    svc = LinkedInService()
    try:
        jobs = await svc.search_jobs(
            keywords='AI Engineer',
            locations=['Hyderabad'],
            experience_level='mid senior',
            posted_within='7d',
            individual_search=True,
            target_companies=['Accenture', 'Deloitte', 'KPMG', 'IBM'],
            offset=3,
            limit=30
        )
        with open('test_with_ind_search.json', 'w+') as f:
            json.dump(jobs, f, indent=5)
        print(json.dumps(jobs, indent=5))
        assert len(jobs) != 0
    except Exception as e:
        print(e)
        assert 0
    finally:
        await svc.close()
    