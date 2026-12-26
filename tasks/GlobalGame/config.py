# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from datetime import timedelta
from enum import Enum
from pydantic import BaseModel, Field

from tasks.GlobalGame.config_emergency import Emergency
from tasks.Component.config_base import ConfigBase, TimeDelta
from tasks.Component.Costume.config import CostumeConfig

class Transport(str, Enum):
    TCP = 'TCP'
    SSL_TLS = 'SSL/TLS'


class TeamFlow(BaseModel):
    enable: bool = Field(default=False, description='enable_help')
    broker: str = Field(default='', description='broker_help')
    port: int = Field(default=8883, description='port_help')
    transport: Transport = Field(default=Transport.TCP, description='transport_help')
    ca: str = Field(default='', description='ca_help')
    username: str = Field(default='', description='username_help')
    password: str = Field(default='', description='password_help')


class AccountRecovery(BaseModel):
    enable: bool = Field(default=True, description='account_recovery_enable_help')
    wait_time: TimeDelta = Field(default=timedelta(minutes=10), description='account_recovery_wait_time_help')
    retry_times: int = Field(default=3, description='account_recovery_retry_times_help')


class GlobalGame(BaseModel):
    emergency: Emergency = Field(default_factory=Emergency)
    account_recovery: AccountRecovery = Field(default_factory=AccountRecovery)
    costume_config: CostumeConfig = Field(default_factory=CostumeConfig)
    team_flow: TeamFlow = Field(default_factory=TeamFlow)

