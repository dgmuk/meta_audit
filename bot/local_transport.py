"""HTTPX transport for the local Windows test; uses aiogram response validation."""
import httpx
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramNetworkError

class LocalSession(BaseSession):
    def __init__(self):
        super().__init__(timeout=20)
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(20,connect=10))

    async def close(self):
        await self.client.aclose()

    async def make_request(self,bot,method,timeout=None):
        data,uploads,files = {},{},{}
        for key,value in method.model_dump(warnings=False).items():
            prepared=self.prepare_value(value,bot=bot,files=files)
            if prepared is not None:
                data[key]=prepared
        for key,file in files.items():
            content=b''.join([chunk async for chunk in file.read(bot)])
            uploads[key]=(file.filename or key,content)
        try:
            response=await self.client.post(self.api.api_url(token=bot.token,method=method.__api_method__),
                data=data,files=uploads or None,timeout=timeout or self.timeout)
        except httpx.HTTPError:
            raise TelegramNetworkError(method=method,message='Local connection failed') from None
        result=self.check_response(bot=bot,method=method,status_code=response.status_code,content=response.text)
        return result.result

    async def stream_content(self,url,headers=None,timeout=30,chunk_size=65536,raise_for_status=True):
        async with self.client.stream('GET',url,headers=headers,timeout=timeout) as response:
            if raise_for_status:
                response.raise_for_status()
            async for chunk in response.aiter_bytes(chunk_size):
                yield chunk
