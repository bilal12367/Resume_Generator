import asyncio
from dotenv import load_dotenv
from agents.browser_agent import BrowserAgent
from langchain.tools import tool
from middleware.monitoring_middleware import MonitoringMiddleware

load_dotenv()

async def main() -> None:

    @tool
    async def ask_user(question: str) -> str:
        """Ask the user a question in the terminal when missing info, an OTP, or confirmation is needed."""
        answer = await asyncio.to_thread(input, f"\n[AGENT ASKS]: {question}\n> ")
        return answer.strip()
    
    async with BrowserAgent(
        system_prompt="""You are a job applier agent. You will be given a link for the job and tools to navigate through browser.
        1. Your task is to navigate through the application forms.
        2. Fill the job application forms with data, by asking the user using ask_user tool the required inputs.
        3. You have to take screenshot every turn, analyze and navigate through the webpages.
        4. Take screenshot, check for any input elements visually, use browser_find to find the text and type and click.
        5. Don't use browser_snapshot to find elements, use browser find it's token efficient.
        6. Once you are done, don't submit the application, ask user back for approval.
        7. Once approval is confirmed, then proceed with the submission.
        Note: If you face any verify human webpage, try clicking on verify human. As you are doing it on behalf of user approval.
        - While verify as human appears, use move xy and click tools instead of snapshotting it. 
        - Don't take screenshot of entire page ever.
        """,
        include_playwright=True,
        include_gmail=False,
        middleware=[MonitoringMiddleware()],
        include_credentials=False,
        include_user_data_tools=False,
        max_snapshot_depth=3,
        max_find_results=8,
        tools=[ask_user]
    ) as agent:
        result = await agent.ainvoke(
            "Go to the following url and continue to fill the application. https://www.vanguardjobs.com/job/24235523/?source=Corporate_Website",
            thread_id="proto-2",
        )
        print(result["messages"][-1].content)

if __name__ == "__main__":
    asyncio.run(main())
    # docker exec <container_name> pg_dump <schema_name> > backup
    

    
