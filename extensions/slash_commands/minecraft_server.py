import asyncio
import base64
import io
from socket import gaierror
from mcstatus import BedrockServer, JavaServer
from mcstatus.responses.bedrock import BedrockStatusResponse
from mcstatus.responses.java import JavaStatusResponse
from main import *


async def handle_java(host: str) -> JavaStatusResponse:
    """Wrap mcstatus, to compress lookup and status into one function."""
    server = await JavaServer.async_lookup(host)
    return await server.async_status()


async def handle_bedrock(host: str) -> BedrockStatusResponse:
    """Wrap mcstatus, to compress lookup and status into one function."""
    # note: `BedrockServer` doesn't have `async_lookup` method, see it's docstring
    server = BedrockServer.lookup(host)
    return await server.async_status()


async def handle_both(host: str) -> JavaStatusResponse | BedrockStatusResponse:
    """Get status from a server which can be either Java or Bedrock.

    The function will ping the server as both Java and as Bedrock at once, and return the first valid response, or fail.
    """
    tasks: list[asyncio.Task[JavaStatusResponse | BedrockStatusResponse]] = [
        asyncio.create_task(handle_java(host)),
        asyncio.create_task(handle_bedrock(host)),
    ]

    try:
        for task in asyncio.as_completed(tasks):
            try:
                result = await task
            except Exception:  # ruff: ignore[try-except-continue, try-except-in-loop]
                continue
            else:
                # Cancel the remaining task, we succeeded
                for t in tasks:
                    if t is not task:
                        t.cancel()
                return result
    finally:
        # Ensure all tasks are cleaned up
        for t in tasks:
            t.cancel()

    raise TimeoutError("No tasks were successful. Is the server offline?")


class MinecraftServerCommand(commands.Cog):
    def __init__(self, bot: LoobiBot):
        self.bot = bot
        self.online_color = 0x00FF00
        self.offline_color = 0xFF0000

    @app_commands.command(
        name="minecraft-server", description="Get the status of a Minecraft server"
    )
    @app_commands.choices(
        server_type=[
            app_commands.Choice(name="Java", value="Java"),
            app_commands.Choice(name="Bedrock", value="Bedrock"),
        ]
    )
    @app_commands.describe(
        ip="The IP of the server",
        server_type="Java or Bedrock server, leave empty to try both",
    )
    @app_commands.rename(server_type="type")
    @app_commands.user_install()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def minecraft_server_command(
        self, interaction: discord.Interaction, ip: str, server_type: str = "both"
    ):
        thinking_task = asyncio.create_task(interaction.response.defer(ephemeral=True))
        try:
            if server_type == "Java":
                status = await handle_java(ip)
            elif server_type == "Bedrock":
                status = await handle_bedrock(ip)
            elif server_type == "both":
                status = await handle_both(ip)
                server_type = (
                    "Java" if isinstance(status, JavaStatusResponse) else "Bedrock"
                )
            else:
                await thinking_task
                await interaction.edit_original_response(
                    content=f"Invalid server type: {server_type}"
                )
                return
        except ValueError:  # invalid port
            await thinking_task
            await interaction.edit_original_response(content="Invalid port")
            return
        except gaierror:  # invalid ip address
            await thinking_task
            await interaction.edit_original_response(content="Invalid address")
            return
        except (TimeoutError, ConnectionRefusedError, OSError) as e:
            embed = discord.Embed(
                color=self.offline_color,
                title=ip,
                description="Offline",
            )
            await thinking_task
            await interaction.edit_original_response(embed=embed)
            return
        except Exception as e:
            await thinking_task
            await interaction.edit_original_response(
                content=f"Something went wrong when trying to check the status of {ip},"
                + f" if this problem continues, please report it to {mention_user(OWNER_ID)}"
            )
            raise e

        embed = discord.Embed(
            color=self.online_color,
            title=ip,
            description=status.motd.to_plain(),
        )
        embed.set_author(name=f"{server_type} server")
        embed.add_field(
            name="Online",
            value=f"Players: {status.players.online}/{status.players.max}",
        )
        embed.set_footer(text=status.version.name)
        if server_type == "Java":
            if status.icon is not None:
                decoded_image = base64.b64decode(
                    status.icon.removeprefix("data:image/png;base64,")
                )
                icon_file = discord.File(
                    io.BytesIO(decoded_image),
                    "server_icon.png",
                )
            else:
                icon_file = discord.File(
                    in_folder(os.path.join("assets", "default_server_icon.png")),
                    "server_icon.png",
                )
            attachments = [icon_file]
            embed.set_thumbnail(url="attachment://server_icon.png")
        else:
            attachments = []
        await thinking_task
        await interaction.edit_original_response(embed=embed, attachments=attachments)


async def setup(bot: LoobiBot):
    await bot.add_cog(MinecraftServerCommand(bot))
