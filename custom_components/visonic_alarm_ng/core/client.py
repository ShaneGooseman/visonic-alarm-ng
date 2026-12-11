"""Create a Client connection to a Visonic PowerMax or PowerMaster Alarm System."""
import asyncio
import collections
from collections.abc import Callable
from datetime import datetime, timezone
from enum import IntEnum
import json
import logging
from pathlib import Path
import re
from typing import Any

from requests import ConnectTimeout, HTTPError

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import persistent_notification
from homeassistant.components.alarm_control_panel import (
    DOMAIN as ALARM_PANEL_DOMAIN,
    AlarmControlPanelState,
)
from homeassistant.components.binary_sensor import (
    DOMAIN as BINARY_SENSOR_DOMAIN,
    BinarySensorDeviceClass,
)
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.image import DOMAIN as IMAGE_DOMAIN
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.components.siren import DOMAIN as SIREN_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN

#from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_CODE,
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PATH,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.exceptions import Unauthorized, UnknownUser
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_platform as ep,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import slugify

from ..const import (
    ALARM_COMMAND_EVENT,
    ALARM_PANEL_CHANGE_EVENT,
    ALARM_PANEL_LOG_FILE_COMPLETE,
    ALARM_PANEL_LOG_FILE_ENTRY,
    ALARM_SENSOR_CHANGE_EVENT,
    ATTR_BYPASS,
    CONF_ALARM_NOTIFICATIONS,
    CONF_ARM_CODE_AUTO,
    CONF_ARM_HOME_ENABLED,
    CONF_ARM_NIGHT_ENABLED,
    CONF_COMMAND,
    CONF_DEVICE_BAUD,
    CONF_DEVICE_TYPE,
    CONF_DIRECT_CONNECTION,
    CONF_DOWNLOAD_CODE,
    CONF_EMER_OFF_DELAY,
    CONF_EMULATION_MODE,
    CONF_ENABLE_REMOTE_ARM,
    CONF_ENABLE_REMOTE_DISARM,
    CONF_ENABLE_SENSOR_BYPASS,
    CONF_EPROM_ATTRIBUTES,
    CONF_ESPHOME_ENTITY_SELECT,
    CONF_EXCLUDE_SENSOR,
    CONF_EXCLUDE_X10,
    CONF_FORCE_KEYPAD,
    CONF_INSTANT_ARM_AWAY,
    CONF_INSTANT_ARM_HOME,
    CONF_LOG_CSV_FN,
    CONF_LOG_CSV_TITLE,
    CONF_LOG_DONE,
    CONF_LOG_EVENT,
    CONF_LOG_MAX_ENTRIES,
    CONF_LOG_REVERSE,
    CONF_LOG_XML_FN,
    CONF_MAGNET_CLOSED_DELAY,
    CONF_MOTION_OFF_DELAY,
    CONF_RETRY_CONNECTION_COUNT,
    CONF_RETRY_CONNECTION_DELAY,
    CONF_SIREN_SOUNDING,
    CONF_X10_COMMAND,
    DEFAULT_DEVICE_BAUD,
    DEVICE_ATTRIBUTE_NAME,
    DEVICE_TYPE_ETHERNET,
    DEVICE_TYPE_USB,
    DOMAIN,
    MANUFACTURER,
    NOTIFICATION_ID,
    NOTIFICATION_TITLE,
    PANEL_ATTRIBUTE_NAME,
    PIN_REGEX,
    PLATFORMS,
    TEXT_CLIENT_VERSION,
    TEXT_DISCONNECTION_COUNT,
    TEXT_LAST_EVENT_ACTION,
    TEXT_LAST_EVENT_NAME,
    TEXT_LAST_EVENT_TIME,
    TEXT_XML_LOG_FILE_TEMPLATE,
    VISONIC_UNIQUE_NAME,
    AvailableNotifications,
    VisonicConfigEntry,
    available_emulation_modes,
    map_panel_status_to_ha_status,
)
from ..protocol.const import (
    PE_EVENT,
    PE_NAME,
    PE_PARTITION,
    PE_TIME,
    AlCommandStatus,
    AlCondition,
    AlConfiguration,
    AlLogPanelEvent,
    AlPanelCommand,
    AlPanelInterface,
    AlPanelMode,
    AlPanelStatus,
    AlSensorCondition,
    AlSensorDevice,
    AlSensorType,
    AlSwitchDevice,
    AlTerminationType,
    AlX10Command,
    PanelConfig,
)
from ..protocol.visonic import VisonicProtocol

def _load_client_version() -> str:
    """Read integration version from manifest.json."""
    try:
        manifest_path = Path(__file__).resolve().parents[1] / "manifest.json"
        return str(json.loads(manifest_path.read_text(encoding="utf-8")).get("version", "unknown"))
    except (OSError, ValueError):
        return "unknown"


CLIENT_VERSION = _load_client_version()

MAX_CLIENT_LOG_ENTRIES = 1000

_LOGGER = logging.getLogger(__name__)

messageDictReason = {
    AlCommandStatus.SUCCESS                             : "Success, sent Command to Panel",
    AlCommandStatus.FAIL_DOWNLOAD_IN_PROGRESS           : "Failed to Send Command To Panel, not supported when downloading EPROM",
    AlCommandStatus.FAIL_INVALID_CODE                   : "Failed to Send Command To Panel, not allowed without valid pin",
    AlCommandStatus.FAIL_USER_CONFIG_PREVENTED          : "Failed to Send Command To Panel, disabled by user settings",
    AlCommandStatus.FAIL_INVALID_STATE                  : "Failed to Send Command To Panel, invalid state requested",
    AlCommandStatus.FAIL_X10_PROBLEM                    : "Failed to Send Command To Panel, general X10 Problem",
    AlCommandStatus.FAIL_PANEL_CONFIG_PREVENTED         : "Failed to Send Command To Panel, disabled by panel settings",
    AlCommandStatus.FAIL_ENTITY_INCORRECT               : "Failed to Send Command To Panel, entity not supported",
    AlCommandStatus.FAIL_PANEL_NO_CONNECTION            : "Failed to Send Command To Panel, no connection to panel",
    AlCommandStatus.FAIL_ABSTRACT_CLASS_NOT_IMPLEMENTED : "Failed to Send Command To Panel, report error to integration author and send a log file"
}

class PanelCondition(IntEnum): # Start at 100 to make them unique for AlarmPanelEventActionList mixing with AlCondition
    CHECK_ARM_DISARM_COMMAND = 100
    CHECK_BYPASS_COMMAND = 101
    CHECK_EVENT_LOG_COMMAND = 102
    CHECK_X10_COMMAND = 103
    CONNECTION = 104
    PANEL_LOG_COMPLETE = 105
    PANEL_LOG_ENTRY = 106

HA_Event_Type = collections.namedtuple('HA_Event_Type', 'name action')  # If action is an empty string then it is not added
AlarmPanelEventActionList = {
    AlCondition.ZONE_UPDATE                 : HA_Event_Type(ALARM_SENSOR_CHANGE_EVENT,     ""),
    AlCondition.PANEL_UPDATE                : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "panelupdate"), 
    AlCondition.PANEL_RESET                 : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "panelreset"),
    AlCondition.PIN_REJECTED                : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "pinrejected"),
    AlCondition.DOWNLOAD_TIMEOUT            : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "timeoutdownload"), 
    AlCondition.WATCHDOG_TIMEOUT_GIVINGUP   : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "timeoutwaiting"), 
    AlCondition.WATCHDOG_TIMEOUT_RETRYING   : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "timeoutactive"), 
    AlCondition.NO_DATA_FROM_PANEL          : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "nopaneldata"), 
    PanelCondition.CONNECTION               : HA_Event_Type(ALARM_PANEL_CHANGE_EVENT,      "connection"),
    PanelCondition.PANEL_LOG_COMPLETE       : HA_Event_Type(ALARM_PANEL_LOG_FILE_COMPLETE, ""),
    PanelCondition.PANEL_LOG_ENTRY          : HA_Event_Type(ALARM_PANEL_LOG_FILE_ENTRY,    ""),
    PanelCondition.CHECK_ARM_DISARM_COMMAND : HA_Event_Type(ALARM_COMMAND_EVENT,           "armdisarm"), 
    PanelCondition.CHECK_BYPASS_COMMAND     : HA_Event_Type(ALARM_COMMAND_EVENT,           "bypass"), 
    PanelCondition.CHECK_EVENT_LOG_COMMAND  : HA_Event_Type(ALARM_COMMAND_EVENT,           "eventlog"), 
    PanelCondition.CHECK_X10_COMMAND        : HA_Event_Type(ALARM_COMMAND_EVENT,           "x10")
}

# Convert byte array to a string of hex values
def toString(array_alpha: bytearray, gap = " "):
    return ("".join(("%02x"+gap) % b for b in array_alpha))[:-len(gap)] if len(gap) > 0 else ("".join("%02x" % b for b in array_alpha))

def convertByteArray(s) -> bytearray:
    return bytearray.fromhex(s)


from .event_coordinator import PanelEventCoordinator
from .event_log import resolve_allowed_log_path, write_panel_event_log_files
from .registry import find_entity_id, rationalise_panel_devices
from .transport import (
    ClientVisonicProtocol,
    async_create_tcp_connection,
    async_create_usb_connection,
    build_usr_sync_baudrate,
)

class VisonicClient:
    """Set up for Visonic devices."""
    
    _LOGGER.debug(f"Initialising Client - Version {CLIENT_VERSION}")

    def __init__(self, hass: HomeAssistant, panelident: int, cf: dict, entry: VisonicConfigEntry):
        """Initialize the Visonic Client."""
        self.hass = hass
        self.entry = entry
        # Get the user defined config
        self.config = cf.copy()
        # Ring buffer of the client log shown in diagnostics. A deque with maxlen
        # discards the oldest entry in O(1); the previous list + pop(0) shifted the
        # whole buffer (up to 1000 pointers) on every single log line.
        self.strlog: collections.deque[str] = collections.deque(maxlen=MAX_CLIENT_LOG_ENTRIES)
        self.panelident = panelident
        self.doingRestart = None
        self._unloading = False
        self.logstate_debug(f"init panel {str(panelident)}  language {str(self.hass.config.language)}")
        self._initialise()
        self.logstate_debug(f"Exclude sensor list = {self.exclude_sensor_list}     Exclude x10 list = {self.exclude_x10_list}")
        self.panel_disconnection_counter = 0
        
    # get the current date and time
    def _getTimeFunction(self) -> datetime:
        return datetime.now(timezone.utc).astimezone()

    def _initialise(self, preserve_entities: bool = False):
        from .. import pmLogEvent_t, pmLogPowerMaxUser_t
        # panel connection
        self.logstate_debug("reset client panel variables")
        
        self.visonic_sensor_setup_lock = asyncio.Lock()
        self.visonic_switch_setup_lock = asyncio.Lock()
        self.visonic_alarm_setup_lock = asyncio.Lock()

        self.alreadyDoingThisFunction = False
        
        self.cvp: ClientVisonicProtocol = None
        self.visonicProtocol : AlPanelInterface = None
        self.SystemStarted = False
        self._serial_baud_rate = int(self.entry.options.get(CONF_DEVICE_BAUD, DEFAULT_DEVICE_BAUD))
        if self._serial_baud_rate == 9600:
            self.connection_baud_list_reset = [ 38400, 9600, 38400, 9600 ]   # Try these bauds in sequence, as each is tried then delete it, once the list is empty then give up
        else:
            self.connection_baud_list_reset = [ 9600, 38400, 9600, 38400 ]   # Try these bauds in sequence, as each is tried then delete it, once the list is empty then give up
        self.connection_baud_list = self.connection_baud_list_reset.copy()

        # variables for creating the event log for csv and xml
        self.csvdata = None
        self.templatedata = None

        self.sensor_task = None
        self.select_task = None
        self.switch_task = None
        self.image_task = None
        
        self.rationalised_ha_devices = False
        
        if not preserve_entities:
            self._createdAlarmPanel = False
            self._stop_listener_registered = False
            self.onChangeHandler = set()
            self.panel_entity_name = {}
            self.image_list = list()
            self.image_button_list: list[int] = list()
            self.zone_measurement_sensors: set[tuple[int, str]] = set()
            self._camera_burst_stamps: dict[tuple[int, int], str] = {}
            self._saved_camera_frames: dict[tuple[int, int, int], int] = {}
            self._created_sensor_ids: set[int] = set()
            self._created_switch_ids: set[int] = set()
            self._sensor_entities: dict[int, list[Any]] = {}
            self._switch_entities: dict[int, list[Any]] = {}

        self.sensor_list = list()
        self.x10_list = list()

        if not preserve_entities:
            self.delayBetweenAttempts = float(self.config.get(CONF_RETRY_CONNECTION_DELAY, 60.0))
            self.totalAttempts = int(self.config.get(CONF_RETRY_CONNECTION_COUNT, 0))

        self.DisableAllCommands = False
        self.ForceStandardMode = False

        self._setupSensorDelays()

        self.myPanelEventCoordinator = None
        self.PanelLastEventName = pmLogPowerMaxUser_t[0]  # get the language translation for "Startup", entry 0 should be the same for all panel models so just use powermax
        self.PanelLastEventAction = pmLogEvent_t[0]       # get the language translation for "Normal"
        #self.logstate_debug(f"client panel variables {self.PanelLastEventName}  {self.PanelLastEventAction}")
        self.PanelLastEventTime = self._getTimeFunction() # .strftime("%d/%m/%Y, %H:%M:%S")

        # Process the exclude sensor list
        self.exclude_sensor_list = self.config.get(CONF_EXCLUDE_SENSOR, list())
        if self.exclude_sensor_list is None or len(self.exclude_sensor_list) == 0:
            self.exclude_sensor_list = []
        if (
            isinstance(self.exclude_sensor_list, str)
            and len(self.exclude_sensor_list) > 0
        ):
            self.exclude_sensor_list = [
                int(e) if e.isdigit() else e
                for e in self.exclude_sensor_list.split(",")
            ]
        # Process the exclude X10 list
        self.exclude_x10_list = self.config.get(CONF_EXCLUDE_X10, list())
        if self.exclude_x10_list is None or len(self.exclude_x10_list) == 0:
            self.exclude_x10_list = []
        if isinstance(self.exclude_x10_list, str) and len(self.exclude_x10_list) > 0:
            self.exclude_x10_list = [
                int(e) if e.isdigit() else e for e in self.exclude_x10_list.split(",")
            ]
        
        self.select_entity_id = self.config.get(CONF_ESPHOME_ENTITY_SELECT, "")
        if self.select_entity_id is None:
            self.select_entity_id = ""
            
        self.logstate_debug(f"ESPHome Select Entity set to: {self.select_entity_id}")

        self.updateConfig()       # Set variables from the config


    def _setupSensorDelays(self):
        # Trigger Off delays to apply for each sensor type
        mc = int(self.config.get(CONF_MOTION_OFF_DELAY, 120))
        dw = int(self.config.get(CONF_MAGNET_CLOSED_DELAY, 120))
        em = int(self.config.get(CONF_EMER_OFF_DELAY, 120))
        
        self.TriggerOffDelayList = {
            BinarySensorDeviceClass.MOTION    : mc,
            BinarySensorDeviceClass.WINDOW    : dw,
            BinarySensorDeviceClass.DOOR      : dw,
            BinarySensorDeviceClass.SMOKE     : em,
            BinarySensorDeviceClass.MOISTURE  : em,
            BinarySensorDeviceClass.GAS       : em,
            BinarySensorDeviceClass.VIBRATION : em,
            BinarySensorDeviceClass.HEAT      : em,
            BinarySensorDeviceClass.SOUND     : em
        }

    def getSensorOnDelay(self, st : BinarySensorDeviceClass):
        if st is not None and st in self.TriggerOffDelayList:
            return self.TriggerOffDelayList[st]
        return 120

    @staticmethod
    def _format_log_msg(msg, *args, **kwargs) -> str:
        """Safely format log messages without failing when pre-formatted f-strings contain '%'."""
        text = str(msg)
        if args:
            try:
                text = text % args
            except TypeError:
                text = f"{text} {args}"
        if kwargs:
            try:
                text = text % kwargs
            except TypeError:
                text = f"{text} {kwargs}"
        return text

    def logstate_debug(self, msg, *args, **kwargs):
        s = "P" + str(self.getPanelID()) + "  " + self._format_log_msg(msg, *args, **kwargs)
        _LOGGER.debug("%s", s)
        self.strlog.append(str(datetime.now(timezone.utc).astimezone()) + "  D " + s)
            
    def logstate_info(self, msg, *args, **kwargs):
        s = "P" + str(self.getPanelID()) + "  " + self._format_log_msg(msg, *args, **kwargs)
        _LOGGER.info(" %s", s)
        self.strlog.append(str(datetime.now(timezone.utc).astimezone()) + "  I " + s)

    def logstate_warning(self, msg, *args, **kwargs):
        s = "P" + str(self.getPanelID()) + "  " + self._format_log_msg(msg, *args, **kwargs)
        _LOGGER.warning("%s", s)
        self.strlog.append(str(datetime.now(timezone.utc).astimezone()) + "  W " + s)

    def getStrLog(self) -> list[str]:
        return list(self.strlog)

    def getEntryID(self):
        return self.entry.entry_id if self.entry is not None else ""

    def getPanelID(self):
        return self.panelident

    def getMyString(self) -> str:
        return self.getDevicePrefix(self.panelident)

    def getAlarmPanelUniqueIdent(self):
        if self.getPanelID() > 0:
            return VISONIC_UNIQUE_NAME + " " + str(self.getPanelID())
        return VISONIC_UNIQUE_NAME

    def createNotification(self, condition : AvailableNotifications, message: str):
        """Create a message in the log file and a notification on the HA Frontend."""
        notification_config = self.config.get(CONF_ALARM_NOTIFICATIONS, list() )
        
        self.logstate_debug(f"notification_config {notification_config}")
        
        if condition == AvailableNotifications.ALWAYS or condition.value in notification_config:
            # Create an info entry in the log file and an HA notification
            self.logstate_info(f"HA Notification: {condition}  {message}")
            persistent_notification.create(
                self.hass,
                message,
                title=NOTIFICATION_TITLE,
                notification_id=f"{NOTIFICATION_ID}_{self.getPanelID()}_{condition.value}",
            )
        else:
            # Just create a log file entry (but indicate that it wasnt shown in the frontend to the user
            self.logstate_info(f"HA Notification (not shown in frontend due to user config), condition is {condition} message={message}")

    def dumpSensorsToStringList(self) -> list:
        if self.visonicProtocol is not None:
            return self.visonicProtocol.dumpSensorsToStringList()
        return []

    def dumpSwitchesToStringList(self) -> list:
        if self.visonicProtocol is not None:
            return self.visonicProtocol.dumpSwitchesToStringList()
        return []

    #def dumpStateToStringList(self) -> list:
    #    if self.visonicProtocol is not None:
    #        return self.visonicProtocol.dumpStateToStringList()
    #    return []

    def isPanelReady(self, partition : int | None = None ) -> bool:
        """Is panel ready"""
        if self.visonicProtocol is not None:
            return self.visonicProtocol.isPanelReady(partition)
        return False

    def getPartitionsInUse(self) -> set | None:
        if self.visonicProtocol is not None:
            return self.visonicProtocol.getPartitionsInUse()
        return None

#    def isPanelTrouble(self, partition : int ) -> bool:
#        """Is panel trouble"""
#        if self.visonicProtocol is not None:
#            return self.visonicProtocol.isPanelTrouble(partition)
#        return False

    def isForceKeypad(self) -> bool:
        """Force Keypad"""
        return self.toBool(self.config.get(CONF_FORCE_KEYPAD, False))

    def isDisableAllCommands(self):
        return self.DisableAllCommands

    def isPowerMaster(self) -> bool:
        if self.visonicProtocol is not None:
            if self.visonicProtocol.isPowerMaster():
                return True
        return False

    def getClientStatusDict(self):
        return { TEXT_DISCONNECTION_COUNT: self.panel_disconnection_counter }

    def isArmHome(self):
        return self.toBool(self.config.get(CONF_ARM_HOME_ENABLED, True))
        
    def isArmNight(self):
        return self.toBool(self.config.get(CONF_ARM_NIGHT_ENABLED, True))

    def isArmWithoutCode(self) -> bool:
        """Is Arm Without Use Code"""
        return self.toBool(self.config.get(CONF_ARM_CODE_AUTO, False))

    def isArmAwayInstant(self) -> bool:
        """Is Arm Away Instant"""
        return self.toBool(self.config.get(CONF_INSTANT_ARM_AWAY, False))

    def isArmHomeInstant(self) -> bool:
        """Is Arm Home Instant"""
        return self.toBool(self.config.get(CONF_INSTANT_ARM_HOME, False))

    def isRemoteArm(self) -> bool:
        """Is it Remote Arm"""
        return self.toBool(self.config.get(CONF_ENABLE_REMOTE_ARM, False))

    def isRemoteDisarm(self) -> bool:
        """Is it Remote Disarm"""
        return self.toBool(self.config.get(CONF_ENABLE_REMOTE_DISARM, False))

    def isSirenActive(self, partition : int | None = None) -> (bool, AlSensorDevice | None):
        """Is the siren active."""
        if self.visonicProtocol is not None:
            return self.visonicProtocol.isSirenActive(partition)
        return (False, None)

    def getPanelStatus(self, partition : int | None = None) -> AlPanelStatus:
        """Get the panel status code."""
        if self.visonicProtocol is not None:
            return self.visonicProtocol.getPanelStatus(partition)
        return AlPanelStatus.UNKNOWN

    def getPanelMode(self) -> AlPanelMode:
        """Get the panel mode."""
        if self.visonicProtocol is not None:
            return self.visonicProtocol.getPanelMode()
        return AlPanelMode.UNKNOWN

    def getPanelModel(self) -> str:
        if self.visonicProtocol is not None:
            return self.visonicProtocol.getPanelModel()
        return None

    def getPanelFixedDict(self) -> dict:
        """Get the panel status."""
        if self.visonicProtocol is not None:
            return self.visonicProtocol.getPanelFixedDict()
        return {}

    def getPanelStatusDict(self, partition : int | None = None, include_extended_status : bool = None) -> dict:
        """Get the panel status."""
        if self.visonicProtocol is not None:
            if include_extended_status is None:
                include_extended_status = self.toBool(self.config.get(CONF_EPROM_ATTRIBUTES, False))
            pd = self.visonicProtocol.getPanelStatusDict(partition, include_extended_status)
            if partition is None:
                # Only add these when there are no partitions at all
                #    The A7 data from the panel is not reliable enough, and I can't find an equivalent B0 message
                pd[TEXT_LAST_EVENT_NAME] = self.PanelLastEventName
                pd[TEXT_LAST_EVENT_ACTION] = self.PanelLastEventAction
                pd[TEXT_LAST_EVENT_TIME] = self.PanelLastEventTime
            if partition is None or partition == 0:
                # Only add this to the main alarm panel entity
                pd[TEXT_CLIENT_VERSION] = CLIENT_VERSION
            return pd
        return {}

    def process_command(self, command: str):
        """Convert object into dict to maintain backward compatibility."""
        if self.visonicProtocol is not None:
            self.logstate_debug("Client command processing %s", command )
            self.visonicProtocol.process_command(command)
        else:
            self.logstate_warning("Client command processing not defined - is there a panel connection?")

    async def _async_save_panel_event_log_files(self, available: int, total: int, templatedata, csvdata: str | None) -> None:
        """Save panel event log files asynchronously without blocking the event loop."""
        xml_fn = self.config.get(CONF_LOG_XML_FN, "")
        csv_fn = self.config.get(CONF_LOG_CSV_FN, "")
        xml_path = resolve_allowed_log_path(self.hass.config.config_dir, xml_fn) if len(xml_fn) > 0 else None
        csv_path = resolve_allowed_log_path(self.hass.config.config_dir, csv_fn) if len(csv_fn) > 0 else None

        if len(xml_fn) > 0 and xml_path is None:
            self.createNotification(
                AvailableNotifications.EVENTLOG_PROBLEM,
                "Panel Event Log - XML path is outside the Home Assistant config directory",
            )
        if len(csv_fn) > 0 and csv_path is None:
            self.createNotification(
                AvailableNotifications.EVENTLOG_PROBLEM,
                "Panel Event Log - CSV path is outside the Home Assistant config directory",
            )

        errors = await self.hass.async_add_executor_job(
            write_panel_event_log_files,
            available,
            total,
            templatedata,
            csvdata,
            xml_path,
            csv_path,
            self.hass.config.path(),
            TEXT_XML_LOG_FILE_TEMPLATE,
            self.toBool(self.config.get(CONF_LOG_CSV_TITLE, False)),
        )
        for err_msg in errors:
            self.createNotification(AvailableNotifications.EVENTLOG_PROBLEM, err_msg)

        if self.toBool(self.config.get(CONF_LOG_DONE, False)):
            self.logstate_debug("Panel Event Log - Firing Completion Event")
            self._fireHAEvent(event_id = PanelCondition.PANEL_LOG_COMPLETE, datadictionary = {"total": total, "available": available})
        self.logstate_debug("Panel Event Log - Complete")

    def process_panel_event_log(self, entry: AlLogPanelEvent):
        """Process a sequence of panel log events."""
        from .. import pmLogEvent_t, pmLogPowerMaxUser_t, pmLogPowerMasterUser_t

        #self._exc_info = None
        #finish_event = asyncio.Event()
        piu = self.getPartitionsInUse()

        reverse = self.toBool(self.config.get(CONF_LOG_REVERSE, False))
        total = 0
        if entry.total is not None and self.config.get(CONF_LOG_MAX_ENTRIES,1) is not None:
            total = min(entry.total, self.config.get(CONF_LOG_MAX_ENTRIES, 1))
        elif entry.total is not None:
            total = entry.total
        elif self.config.get(CONF_LOG_MAX_ENTRIES, 1) is not None:
            total = self.config.get(CONF_LOG_MAX_ENTRIES, 1)
        current = entry.current  # only used for output and not for logic
        if reverse:
            current = total + 1 - entry.current
        # Fire event visonic_alarm_panel_event_log

        # Initialise values
        if entry.current == 1:
            self.templatedata = []
            self.csvdata = ""
            self.logstate_debug(f"Panel Event Log - Processing")

        eventStr = "Unknown"
        if 0 <= entry.event <= 151:
            if len(pmLogEvent_t[entry.event]) > 0:
                eventStr = pmLogEvent_t[entry.event]
            else:
                self.logstate_debug(f"[process_panel_event_log] Found unknown log event {entry.event}")

        if self.isPowerMaster(): # PowerMaster models
            zoneStr = pmLogPowerMasterUser_t[entry.zone] if entry.zone in pmLogPowerMasterUser_t else "Unknown"
        else:
            zoneStr = pmLogPowerMaxUser_t[entry.zone] if entry.zone in pmLogPowerMaxUser_t else "Unknown"

        if (
            self.toBool(self.config.get(CONF_LOG_EVENT, False))
            and entry.current <= total
        ):  
            datadictionary = {"current": current,
                              "total": total,
                              "date": entry.dateandtime,
                              #"time": entry.time,
                              "partition": 0,
                              "zone": zoneStr,
                              "event": eventStr,
            }
            
            if piu is not None and len(piu) > 0:
                datadictionary["partition"] = entry.partition
            
            self._fireHAEvent(event_id = PanelCondition.PANEL_LOG_ENTRY, datadictionary = datadictionary)
            #self.logstate_debug(f"    Event Log {entry.current} of {entry.total}   event {datadictionary}")
        
        if self.csvdata is not None and self.templatedata is not None:
            # Accumulating CSV Data
            if piu is not None and len(piu) > 0:
                csvtemp = (f"{current}, {total}, {entry.partition}, {entry.dateandtime}, {zoneStr}, {eventStr}\n")
            else:
                csvtemp = (f"{current}, {total}, 0, {entry.dateandtime}, {zoneStr}, {eventStr}\n")
            
            if reverse:
                self.csvdata = csvtemp + self.csvdata
            else:
                self.csvdata = self.csvdata + csvtemp

            # Accumulating Data for the XML generation
            dd = {
                "partition": "0",
                "current": f"{current}",
                "date": f"{entry.dateandtime}",
                #"time": f"{entry.time}",
                "zone": f"{zoneStr}",
                "event": f"{eventStr}",
            }

            if piu is not None and len(piu) > 0:
                dd["partition"] = f"{entry.partition}"

            self.templatedata.append(dd)

            if entry.current == total:
                self.logstate_debug(
                    "Panel Event Log - Received last entry  reverse=%s  xmlfilenamelen=%s csvfilenamelen=%s",
                    str(reverse),
                    len(self.config.get(CONF_LOG_XML_FN, "")),
                    len(self.config.get(CONF_LOG_CSV_FN, "")),
                )

                if reverse:
                    self.templatedata.reverse()

                templatedata_snapshot = self.templatedata
                csvdata_snapshot = self.csvdata
                self.csvdata = None
                self.templatedata = None

                self.hass.async_create_task(
                    self._async_save_panel_event_log_files(
                        entry.total, total, templatedata_snapshot, csvdata_snapshot
                    )
                )

    # This is not called from anywhere, use it for debug purposes and/or to clear all entities from HA
    def printAllEntities(self, delete_as_well : bool = False):
        entity_reg = er.async_get(self.hass)
        entity_entries = er.async_entries_for_config_entry(entity_reg, self.getEntryID())
        for damn in entity_entries:
            _LOGGER.debug(f"         entity {damn}")
            if delete_as_well:
                entity_reg.async_remove(damn.entity_id)

        # clear out all devices from the registry to recreate them, if the user has added/removed devices then this ensures that its a clean start
        device_reg = dr.async_get(self.hass)
        device_entries = dr.async_entries_for_config_entry(device_reg, self.getEntryID())
        for damn in device_entries:
            _LOGGER.debug(f"         device {damn}")
            if delete_as_well:
                device_reg.async_remove_device(damn.id)

        # The platforms do not initially exist, but after a reload they already exist
        platforms = ep.async_get_platforms(self.hass, DOMAIN)
        _LOGGER.debug(f"         platforms {platforms}")
   
    async def _setupVisonicEntity(self, specific_domain, param = None):
        """Setup a platform and add an entity using the dispatcher."""
        if param is None:
            async_dispatcher_send( self.hass, f"{DOMAIN}_{self.getEntryID()}_add_{specific_domain}" )
        else:
            async_dispatcher_send( self.hass, f"{DOMAIN}_{self.getEntryID()}_add_{specific_domain}", param )

    def onNewSwitch(self, create : bool, dev: AlSwitchDevice): 
        self.hass.loop.create_task(self.async_onNewSwitch(create, dev))

    async def async_onNewSwitch(self, create : bool, dev: AlSwitchDevice): 
        """Process a new x10."""
        # Check to ensure variables are set correctly
        if self.hass is None:
            self.logstate_warning("Attempt to add X10 switch when hass is undefined")
            return
        if dev is None:
            self.logstate_warning("Attempt to add X10 switch when sensor is undefined")
            return
        if dev.getDeviceID() is None:
            self.logstate_warning("Switch callback but Switch Device ID is None")
            return
        if dev.isEnabled() and dev.getDeviceID() not in self.exclude_x10_list:
            dev.onChange(self.onSwitchChange)
            async with self.visonic_switch_setup_lock:
                d = dev.createFriendlyName()
                name = slugify(self.getDevicePrefix(self.panelident) + d).lower()
                identifiers = {(DOMAIN, name)}
                device_registry = dr.async_get(self.hass)
                stype = dev.getType()
                dev_id = dev.getDeviceID()
                if create and dev not in self.x10_list:
                    n = (
                        f"Visonic {d}"
                        if self.panelident == 0
                        else f"Visonic P{self.panelident} {d}"
                    )
                    dreg = device_registry.async_get_or_create(
                        config_entry_id=self.entry.entry_id,
                        identifiers=identifiers,
                        name=n,
                        manufacturer=MANUFACTURER,
                        model=(
                            stype.replace("_", " ").title() if stype is not None else "Unknown"
                        ),
                    )

                    self.logstate_debug(f"X10 Switch list {dev_id=}")
                    self.x10_list = [x for x in self.x10_list if x.getDeviceID() != dev_id]
                    self.x10_list.append(dev)
                    if dev_id in self._created_switch_ids:
                        for entity in list(self._switch_entities.get(dev_id, [])):
                            entity.rebind_device(dev)
                    else:
                        self._created_switch_ids.add(dev_id)
                        await self._setupVisonicEntity(SWITCH_DOMAIN, dev)
                elif not create and (dev in self.x10_list or dev_id in self._created_switch_ids):
                    # delete
                    self.x10_list = [x for x in self.x10_list if x.getDeviceID() != dev_id]
                    self._created_switch_ids.discard(dev_id)
                    self._switch_entities.pop(dev_id, None)
                    self.logstate_debug(f"X10 Device {dev_id} to be deleted")
                    device_entry = device_registry.async_get_device(identifiers=identifiers)
                    if device_entry:
                        device_registry.async_remove_device(device_entry.id)
                    if self.rationalised_ha_devices and self.getPanelMode() in [AlPanelMode.POWERLINK, AlPanelMode.POWERLINK_BRIDGED, AlPanelMode.STANDARD_PLUS]:
                        # If startup has completed, the devices have already been rationalise once, and we're in an appropriate panel mode
                        #   otherwise wait until all sensors are installed
                        self.rationalise_ha_devices()
                else:
                    self.logstate_debug(f"X10 Device {dev.getDeviceID()} already in the list")

    def getDevicePrefix(self, panel_ident: int) -> str:
        """Get my string."""
        if panel_ident > 0:
            return f"{DOMAIN}_p{panel_ident}_"
        return f"{DOMAIN}_"

    def _setupAlarmPanel(self):
        self.hass.loop.create_task(self._async_setupAlarmPanel())

    async def _async_setupAlarmPanel(self):
        # This sets up the Alarm Panel, or the Sensor to represent a panel state
        #   It is called from multiple places, the first one wins
        async with self.visonic_alarm_setup_lock:
            if not self._createdAlarmPanel:
                self._createdAlarmPanel = True
                model = self.visonicProtocol.getPanelModel()
                identifiers={(DOMAIN, self.getAlarmPanelUniqueIdent())}
                device_registry = dr.async_get(self.hass)
                device_registry.async_get_or_create(
                    config_entry_id=self.entry.entry_id,
                    identifiers=identifiers,
                    #name=self.getAlarmPanelUniqueIdent(),
                    manufacturer=MANUFACTURER,
                    model=model,
                )
                if self.DisableAllCommands:
                    self.logstate_debug("Creating Sensor for Alarm indications")
                    await self._setupVisonicEntity(SENSOR_DOMAIN, False)
                else:
                    self.logstate_debug("Creating Any Alarm Panel Partition Entities")
                    await self._setupVisonicEntity(ALARM_PANEL_DOMAIN, False)
                    await self._setupVisonicEntity(SIREN_DOMAIN)

    def onNewSensor(self, create : bool, sensor: AlSensorDevice):
        self.hass.loop.create_task(self.async_onNewSensor(create, sensor))

    async def async_onNewSensor(self, create : bool, sensor: AlSensorDevice):
        """Process a new sensor."""
        # Check to ensure variables are set correctly
        if self.hass is None:
            self.logstate_warning("Visonic attempt to add sensor when hass is undefined")
            return
        if sensor is None:
            self.logstate_warning("Visonic attempt to add sensor when sensor is undefined")
            return
        if sensor.getDeviceID() is None:
            self.logstate_warning("Sensor callback but Sensor Device ID is None")
            return
        if sensor.getDeviceID() not in self.exclude_sensor_list:
            async with self.visonic_sensor_setup_lock:
                sensor.onChange(self.onSensorChange)

                area_reg = ar.async_get(self.hass)
                area_map = {
                    area.id: area.name
                    for area in area_reg.async_list_areas()
                }
                suggested_area: str | None = None
                loc : tuple[str,str] = sensor.getZoneLocation()
                for areavalue in area_map.values():
                    if loc[0].casefold() == areavalue.casefold() or loc[1].casefold() == areavalue.casefold():
                        suggested_area = areavalue
                        break

                d = sensor.createFriendlyName()
                name = slugify(self.getDevicePrefix(self.panelident) + d).lower()
                identifiers = {(DOMAIN, name)}
                device_registry = dr.async_get(self.hass)
                dev_id = sensor.getDeviceID()
                if create and sensor not in self.sensor_list:
                    st: AlSensorType = sensor.getSensorType()
                    st: str = str(st).title()
                    if (sm:=sensor.getSensorModel()).casefold() != "Unknown".casefold() and st.casefold() != sm.casefold():
                        st = f"{st} ({sm})"
                    s = f"{st} Sensor"
                    n = (
                        f"Visonic {d}"
                        if self.panelident == 0
                        else f"Visonic P{self.panelident} {d}"
                    )
                    dev = device_registry.async_get_or_create(
                        config_entry_id=self.entry.entry_id,
                        identifiers=identifiers,
                        name=n,
                        manufacturer=MANUFACTURER,
                        model=s.replace("_", " "),
                        **({"suggested_area": suggested_area} if suggested_area is not None else {}),
                        #model_id=model,
                        #via_device=(DOMAIN, name),
                    )
                    self.logstate_debug("Adding Sensor %s", sensor)
                    self.sensor_list = [s_old for s_old in self.sensor_list if s_old.getDeviceID() != dev_id]
                    self.sensor_list.append(sensor)
                    if dev_id in self._created_sensor_ids:
                        for entity in list(self._sensor_entities.get(dev_id, [])):
                            entity.rebind_device(sensor)
                    else:
                        self._created_sensor_ids.add(dev_id)
                        await self._setupVisonicEntity(BINARY_SENSOR_DOMAIN, sensor)
                        # If not Standard Mode (i.e. Powerlink) and the user has allowed sensors to be bypassed, then create select entities
                        if not self.ForceStandardMode and self.toBool(self.config.get(CONF_ENABLE_SENSOR_BYPASS, False)):
                            # The connection to the panel allows interaction with the sensor, including the arming/bypass of the sensors
                            await self._setupVisonicEntity(SELECT_DOMAIN, sensor)
                elif not create and (sensor in self.sensor_list or dev_id in self._created_sensor_ids):
                    # delete
                    self.sensor_list = [s_old for s_old in self.sensor_list if s_old.getDeviceID() != dev_id]
                    self._created_sensor_ids.discard(dev_id)
                    self._sensor_entities.pop(dev_id, None)
                    if dev_id in self.image_list:
                        self.image_list.remove(dev_id)
                    if dev_id in self.image_button_list:
                        self.image_button_list.remove(dev_id)
                    self.zone_measurement_sensors = {
                        item for item in self.zone_measurement_sensors if item[0] != dev_id
                    }
                    self.logstate_debug(f"Sensor Zone Z{dev_id:0>2} to be deleted, also need to delete the select entity if it was created")
                    dev = device_registry.async_get_device(identifiers=identifiers)
                    if dev:
                        device_registry.async_remove_device(dev.id)
                    if self.rationalised_ha_devices and self.getPanelMode() in [AlPanelMode.POWERLINK, AlPanelMode.POWERLINK_BRIDGED, AlPanelMode.STANDARD_PLUS]:
                        # If startup has completed, the devices have already been rationalise once, and we're in an appropriate panel mode
                        #   otherwise wait until all sensors are installed
                        self.rationalise_ha_devices()
                else:
                    self.logstate_debug(f"Sensor Zone Z{sensor.getDeviceID():0>2} already in the lists")
            if not self.DisableAllCommands and sensor.getDeviceID() not in self.image_list and sensor.getSensorType() == AlSensorType.CAMERA:
                await self.create_image_entity(sensor)
            await self.create_zone_measurement_entities(sensor)
        else:
            self.logstate_debug(f"Sensor {sensor.getDeviceID()} in exclusion list")

    async def create_image_entity(self, sensor: AlSensorDevice):
        # The issue is that PIR Sensors could be detected and created without knowing that it's a Camera PIR Sensor until too late
        # We might not know the sensor type when we first startup, could be standard mode or whatever
        self.logstate_debug("Adding Sensor Image %s", sensor)
        async with self.visonic_sensor_setup_lock:
            dev_id = sensor.getDeviceID()
            if sensor.getSensorType() == AlSensorType.CAMERA:
                if dev_id not in self.image_list:
                    self.image_list.append(dev_id)
                    # The connection to the panel allows interaction with the sensor, including asking to get the image from a camera
                    await self._setupVisonicEntity(IMAGE_DOMAIN, sensor)
                if (
                    self.toBool(self.config.get(CONF_DIRECT_CONNECTION, False))
                    and dev_id not in self.image_button_list
                ):
                    self.image_button_list.append(dev_id)
                    await self._setupVisonicEntity(BUTTON_DOMAIN, sensor)
                    if (dev_id, "image_progress") not in self.zone_measurement_sensors:
                        self.zone_measurement_sensors.add((dev_id, "image_progress"))
                        await self._setupVisonicEntity(SENSOR_DOMAIN, (sensor, "image_progress"))

    async def create_zone_measurement_entities(self, sensor: AlSensorDevice):
        """Create native temperature/illuminance sensor entities when a zone reports them."""
        async with self.visonic_sensor_setup_lock:
            dev_id = sensor.getDeviceID()
            if sensor.getTemperature() is not None and (dev_id, "temperature") not in self.zone_measurement_sensors:
                self.zone_measurement_sensors.add((dev_id, "temperature"))
                await self._setupVisonicEntity(SENSOR_DOMAIN, (sensor, "temperature"))
            if sensor.getLux() is not None and (dev_id, "lux") not in self.zone_measurement_sensors:
                self.zone_measurement_sensors.add((dev_id, "lux"))
                await self._setupVisonicEntity(SENSOR_DOMAIN, (sensor, "lux"))

    def register_sensor_entity(self, device_id: int, entity: Any) -> Callable[[], None]:
        """Track a HA entity bound to a sensor device_id so reconnects can rebind it in-place."""
        entities = self._sensor_entities.setdefault(device_id, [])
        if entity not in entities:
            entities.append(entity)

        def _unregister() -> None:
            lst = self._sensor_entities.get(device_id)
            if lst is not None:
                try:
                    lst.remove(entity)
                except ValueError:
                    pass
                if not lst:
                    self._sensor_entities.pop(device_id, None)

        return _unregister

    def register_switch_entity(self, device_id: int, entity: Any) -> Callable[[], None]:
        """Track a HA entity bound to a switch device_id so reconnects can rebind it in-place."""
        entities = self._switch_entities.setdefault(device_id, [])
        if entity not in entities:
            entities.append(entity)

        def _unregister() -> None:
            lst = self._switch_entities.get(device_id)
            if lst is not None:
                try:
                    lst.remove(entity)
                except ValueError:
                    pass
                if not lst:
                    self._switch_entities.pop(device_id, None)

        return _unregister

    def _zone_entity_id(self, device_id: int, domain: str, friendly_name: str, unique_suffix: str) -> str | None:
        """Resolve the entity_id Home Assistant assigned to a zone or X10 entity.

        The zone-info service and the command events used to build the entity_id
        from the panel data (``binary_sensor.visonic_z01``), which is not the id
        Home Assistant generates for these entities (``binary_sensor.visonic_z01_zone``),
        so every entry they published pointed at a non-existent entity.
        """
        tracked = self._switch_entities if domain == SWITCH_DOMAIN else self._sensor_entities
        entity_id = find_entity_id(tracked.get(device_id, ()), domain, unique_suffix)
        if entity_id is not None:
            return entity_id

        # The entity has not registered itself yet (a service call during start-up,
        # or an entity created before the reload). Resolve it through the registries.
        identifier = slugify(self.getDevicePrefix(self.panelident) + friendly_name).lower()
        device_entry = dr.async_get(self.hass).async_get_device(identifiers={(DOMAIN, identifier)})
        if device_entry is None:
            return None
        entity_registry = er.async_get(self.hass)
        for entry in er.async_entries_for_device(entity_registry, device_entry.id):
            if entry.domain == domain and str(entry.unique_id).endswith(unique_suffix):
                return entry.entity_id
        return None

    def _notify_entities_disconnected(self) -> None:
        """Mark bound sensor and switch entities unavailable while panel connection is down."""
        for entities in list(self._sensor_entities.values()):
            for entity in list(entities):
                if hasattr(entity, "mark_disconnected"):
                    entity.mark_disconnected()
        for entities in list(self._switch_entities.values()):
            for entity in list(entities):
                if hasattr(entity, "mark_disconnected"):
                    entity.mark_disconnected()

    def onChange(self, callback : Callable):
        self.onChangeHandler.add(callback)
        def _unsubscribe():
            self.onChangeHandler.discard(callback)
        return _unsubscribe

    def setPartitionNaming(self, partition : int | None = None, panel_entity_name : str | None = None):
        if panel_entity_name is not None and partition is not None and 1 <= partition <= 3:
            #if partition is None:
            #    partition = 1
            self.panel_entity_name[partition] = panel_entity_name

    def _fire_on_change_handlers(self):
        # Call all the registered client change handlers
        for cb in list(self.onChangeHandler):
            cb()

    def _fireHAEvent(self, event_id: AlCondition | PanelCondition, datadictionary: dict):
        # Check to ensure variables are set correctly
        if self.hass is None:
            self.logstate_warning("Attempt to generate HA event when hass is undefined")
            return

        #if not self._createdAlarmPanel:
        #    self._setupAlarmPanel()

        if event_id is None:
            self.logstate_warning("Attempt to generate HA event when Event Type is undefined")
            return

        self._fire_on_change_handlers()
        
        if event_id in AlarmPanelEventActionList: # Event must be in the list to send out
            name = AlarmPanelEventActionList[event_id].name
            a = {}
            a[PANEL_ATTRIBUTE_NAME] = self.getPanelID()
            
            if len(AlarmPanelEventActionList[event_id].action) > 0:       # name == ALARM_PANEL_CHANGE_EVENT or name == ALARM_COMMAND_EVENT:
                a["action"] = AlarmPanelEventActionList[event_id].action

            if datadictionary is not None:
                piu = self.getPartitionsInUse()
                self.logstate_debug(f"Client [_fireHAEvent]  Partitions in use {piu}")
                
                #if piu is not None and len(piu) > 0 and PE_PARTITION not in datadictionary:
                #    # if partitions in use and PE_PARTITION is not in the datadictionary then add the first partition 
                #    self.logstate_debug(f"Client [_fireHAEvent]      Not creating HA Event as partitions in use {piu} but PE_PARTITION not in datadictionary")
                #    a["panel_id"] = Platform.ALARM_CONTROL_PANEL + "." + slugify(self.getAlarmPanelUniqueIdent())
                #    #datadictionary[PE_PARTITION] = list(piu)[0]
                #    #self.logstate_debug(f"Client [_fireHAEvent]      $$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$   Partition value not set correctly in HA event")
                
                if piu is not None and len(piu) > 0 and PE_PARTITION in datadictionary:
                    self.logstate_debug(f"Client [_fireHAEvent]      {datadictionary[PE_PARTITION]=}   {self.panel_entity_name=}")
                    if datadictionary[PE_PARTITION] in self.panel_entity_name:
                        a["panel_id"] = Platform.ALARM_CONTROL_PANEL + "." + slugify(self.panel_entity_name[datadictionary[PE_PARTITION]])   # Platform.ALARM_CONTROL_PANEL + "." + slugify(self.getAlarmPanelUniqueIdent())
                    else:
                        self.logstate_debug(f"Client [_fireHAEvent]      Not creating HA Event as Alarm Entities not fully created, partition = {datadictionary[PE_PARTITION]}")
                        return
                        #a["panel_id"] = Platform.ALARM_CONTROL_PANEL + "." + slugify(self.getAlarmPanelUniqueIdent())
                else:
                    if piu is None and PE_PARTITION in datadictionary:
                        # if no used partitions and PE_PARTITION in datadictionary then remove it
                        self.logstate_debug(f"Client [_fireHAEvent]      Something weird going on, partition set but we think no partitions in the panel, partition = {datadictionary[PE_PARTITION]}")
                        del datadictionary[PE_PARTITION]
                    a["panel_id"] = Platform.ALARM_CONTROL_PANEL + "." + slugify(self.getAlarmPanelUniqueIdent())

                b = datadictionary.copy()
                dd = {**a, **b}
                self.logstate_debug(f"Client [_fireHAEvent]  Sending HA Event {name}  {dd}")
                self.hass.bus.fire( name, dd )
            else:
                self.logstate_debug(f"Client [_fireHAEvent]  Sending HA Event {name}  {a}")
                self.hass.bus.fire( name, a )

    def onSensorChange(self, sensor : AlSensorDevice, c : AlSensorCondition):
        self.logstate_debug(f"onSensorChange {c.name} {sensor}")
        # Check to make sure we have an image entity created for this sensor
        if not self.DisableAllCommands and sensor.getDeviceID() not in self.image_list and sensor.getSensorType() == AlSensorType.CAMERA:
            self.hass.async_create_task(self.create_image_entity(sensor))
        dev_id = sensor.getDeviceID()
        if (
            (sensor.getTemperature() is not None and (dev_id, "temperature") not in self.zone_measurement_sensors)
            or (sensor.getLux() is not None and (dev_id, "lux") not in self.zone_measurement_sensors)
        ):
            self.hass.async_create_task(self.create_zone_measurement_entities(sensor))
        if c == AlSensorCondition.CAMERA:
            for other_id, entities in self._sensor_entities.items():
                if other_id != dev_id:
                    for ent in entities:
                        refresh = getattr(ent, "_on_client_change", None)
                        if callable(refresh) and hasattr(ent, "async_press"):
                            refresh()
        if c == AlSensorCondition.CAMERA and sensor.hasJPG and getattr(sensor, "jpg_data", None):
            self.hass.async_create_task(self._async_save_camera_media(sensor))

    def isImageDownloadInProgress(self) -> bool:
        """Return True if any Camera PIR zone is currently downloading images."""
        img_mgr = getattr(self.visonicProtocol, "ImageManager", None)
        if img_mgr is not None and img_mgr.isImageDataInProgress():
            return True
        return any(getattr(s, "image_status", None) == "downloading" for s in self.sensor_list)

    async def _async_save_camera_media(self, sensor: AlSensorDevice) -> None:
        """Persist each Camera PIR frame and compose burst GIF/MP4 in Home Assistant media."""
        from .camera_media import save_camera_burst_frame

        dev_id = sensor.getDeviceID()
        jpg_data = getattr(sensor, "jpg_data", None)
        if dev_id is None or not jpg_data:
            return
        unique_id = int(getattr(sensor, "jpg_unique_id", 0))
        image_id = int(getattr(sensor, "jpg_image_id", 0))
        if image_id <= 0:
            return
        frame_key = (dev_id, unique_id, image_id)
        data_len = len(jpg_data)
        if self._saved_camera_frames.get(frame_key) == data_len:
            return
        self._saved_camera_frames[frame_key] = data_len
        jpg_time = getattr(sensor, "jpg_time", None)
        key = (dev_id, unique_id)
        if key not in self._camera_burst_stamps:
            stamp = jpg_time.strftime("%Y%m%d_%H%M%S") if jpg_time is not None else "burst"
            self._camera_burst_stamps[key] = stamp
        burst_stamp = self._camera_burst_stamps[key]
        media_dirs = getattr(self.hass.config, "media_dirs", None) or {}
        media_root = media_dirs.get("local") or self.hass.config.path("media")
        loc = sensor.getZoneLocation()
        location = loc[0] if isinstance(loc, tuple) and loc else loc
        try:
            await self.hass.async_add_executor_job(
                save_camera_burst_frame,
                media_root,
                dev_id,
                location,
                image_id,
                bytes(jpg_data),
                burst_stamp,
            )
        except Exception as err:
            self.logstate_debug(f"Failed to save camera burst media for zone {dev_id}: {err}")
    
    def onSwitchChange(self, switch : AlSwitchDevice):
        #self.logstate_debug(f"onSwitchChange {switch}")
        pass

    def rationalise_ha_devices(self):
        rationalise_panel_devices(
            hass=self.hass,
            entry_id=self.getEntryID(),
            panel_ident=self.getAlarmPanelUniqueIdent(),
            prefix=self.getMyString(),
            sensor_list=self.sensor_list,
            x10_list=self.x10_list,
            log_debug=self.logstate_debug,
        )

        # Get the entities that are associated with this config
#        entity_entries = er.async_entries_for_config_entry(entity_reg, self.getEntryID())

        #for entity in entity_entries:
        #    self.logstate_debug(f"        HA Entity BEFORE {entity}")

        # Filter the entities for this panel ID (so we dont remove entities for other panels that may still be valid)
#        entity_entries = filterEntitybyPanelIdent(entity_entries, self.getPanelID())

        # Clear out all entities not created by this panel
#        for entity in entity_entries:
#            self.logstate_debug(f"        HA Entity        {entity}")
#            if entity.unique_id not in my_entities:
#                self.logstate_debug(f"               Deleting this entity from HA")
#                entity_reg.async_remove(entity.entity_id)

        # The platforms do not initially exist, but after a reload they already exist
        #platforms = ep.async_get_platforms(self.hass, DOMAIN)
        #self.logstate_debug(f"         platforms {platforms}")

    def setSelectEntity(self, option : str):
        """
        Safely set a select entity to the given option.
        :param option: The option value to select
        """

        # Get current entity
        state_obj = self.hass.states.get(self.select_entity_id)
        if state_obj is None:
            raise ValueError(f"Entity {self.select_entity_id} not found")

        # Get available options
        options = state_obj.attributes.get("options", [])
        if not options:
            raise ValueError(f"No options found for {self.select_entity_id}")

        # Check if the requested option is valid
        if option not in options:
            raise ValueError(f"Invalid option '{option}' for {self.select_entity_id}. Valid options: {options}")

        self.logstate_debug(f"Setting select value {option}")
        # Call the service to select the option
        self.hass.loop.call_soon_threadsafe(
            self.hass.async_create_task,
            self.hass.services.async_call(
                "select",
                "select_option",
                {
                    "entity_id": self.select_entity_id,
                    "option": option
                }
            )
        )
        self.logstate_debug(f"     Done")

    def save_working_baud(self, baud: int):
        """Copy existing options and update baud."""
        options = dict(self.entry.options)
        options_baud = int(options.get(CONF_DEVICE_BAUD, 0))
        if options_baud != baud and baud in [9600, 38400]:
            options[CONF_DEVICE_BAUD] = baud
            # Update the config entry options
            self.hass.config_entries.async_update_entry(self.entry, options=options)

    def changeBaud(self, baud : int):

        async def set_panel_baud_and_change_serial_connection(path, baud: int):
            self.logstate_debug(f"Setting Baud {baud}")
            retval = await self.visonicProtocol.setPanelBaud(baud) # It will only do this for powermaster panels and when in powerlink mode
            if retval == AlCommandStatus.SUCCESS:
                self.logstate_debug(f"    Baud set in panel, send queue is empty")
                # change serial connection
                self._serial_baud_rate = baud
                # Close existing connection
                #    Calling close() means that the callback is not called on "connection_lost"
                await self._stopCommsTask()
                self.cvp = await self.async_create_usb_visonic_connection(vp=self.visonicProtocol, path=path, baud=baud)
                self.logstate_debug(f"Baud rate updated successfully!")
            else:
                self.logstate_debug(f"Panel baud not changed {retval}")

        async def set_panel_baud_and_select_entity(baud: int):
            if self.select_entity_id and valid_entity_id(self.select_entity_id):
                self.logstate_debug(f"Setting Baud {baud}")
                retval = await self.visonicProtocol.setPanelBaud(baud) # It will only do this for powermaster panels and when in powerlink mode
                if retval == AlCommandStatus.SUCCESS:
                    self.logstate_debug(f"    Baud set in panel, send queue is empty")
                    self.setSelectEntity(str(baud))
                    self.logstate_debug(f"Select updated successfully!")
                else:
                    self.logstate_debug(f"Panel baud not changed {retval}")
            else:
                self.logstate_debug(f"NOT attempting to change Baud {baud}, entity id invalid")

        async def set_panel_baud_and_usr_sync(baud: int):
            self.logstate_debug(f"Setting Baud {baud} via USR Sync Baudrate")
            set_panel_baud = getattr(self.visonicProtocol, "setPanelBaud", None)
            retval = await set_panel_baud(baud) if callable(set_panel_baud) else AlCommandStatus.FAIL_INVALID_STATE
            transport = getattr(self.cvp, "_transport", None)
            if retval == AlCommandStatus.SUCCESS and transport is not None:
                transport.write(build_usr_sync_baudrate(baud))
                self._serial_baud_rate = baud
                self.logstate_debug(f"USR Sync Baudrate sent for {baud} bps")
            else:
                self.logstate_debug(f"Panel baud not changed {retval}")

        if self.SystemStarted and self.visonicProtocol is not None:
            try:
                device_type = self.config.get(CONF_DEVICE_TYPE, "")     # This must be set so default is an invalid setting
                self.logstate_debug("[change baud] Comms Device Type is %s", device_type)
                if device_type == DEVICE_TYPE_ETHERNET:
                    if self.select_entity_id and valid_entity_id(self.select_entity_id):
                        self.hass.loop.create_task(set_panel_baud_and_select_entity(baud))
                    elif self.toBool(self.config.get(CONF_DIRECT_CONNECTION, False)):
                        self.hass.loop.create_task(set_panel_baud_and_usr_sync(baud))
                    else:
                        self.logstate_debug(f"NOT attempting to change Baud {baud}, entity id invalid")
                elif device_type == DEVICE_TYPE_USB:
                    path = self.config.get(CONF_PATH, "COM0")
                    self.hass.loop.create_task(set_panel_baud_and_change_serial_connection(path, baud))

            except ValueError as e:
                self.logstate_debug(f"Failed to update select: {e}")
        else:
            self.logstate_debug(f"       System not started or ESPHome Select Entity not set or invalid: {self.select_entity_id}")
        
    def sendEvent(self, event_id: AlCondition | PanelCondition, data : dict):

        if event_id == AlCondition.PANEL_UPDATE and data is not None and len(data) == 3:
            self.PanelLastEventName = data[PE_NAME]
            self.PanelLastEventAction = data[PE_EVENT]
            self.PanelLastEventTime = data[PE_TIME]
        
        self._fireHAEvent(event_id = event_id, datadictionary = data if data is not None else {} )

        if event_id == AlCondition.DOWNLOAD_SUCCESS:        # download success        
            # Update the friendly name of the control flow
            pm = self.getPanelModel()
            s = "Panel " + str(self.getPanelID()) + " (" + ("Unknown" if pm is None else pm) + ")"
            # update the title
            self.hass.config_entries.async_update_entry(self.entry, title=s)

        if event_id == AlCondition.STARTUP_SUCCESS:        # Startup Success
            # set baud list back to default ready if there's a disconection
            self.connection_baud_list = self.connection_baud_list_reset.copy()

            if not self.rationalised_ha_devices and self.getPanelMode() in [AlPanelMode.POWERLINK, AlPanelMode.POWERLINK_BRIDGED, AlPanelMode.STANDARD_PLUS]:
                self.rationalised_ha_devices = True
                self.rationalise_ha_devices()
            
            if (p := self.getPartitionsInUse()) is not None:
                self.logstate_debug(f"   Startup Complete, number of partitions in panel = {len(p)}   they are {p}")
            else:
                self.logstate_debug(f"   Startup Complete, no partitions in panel")
            if not self._createdAlarmPanel:
                self._setupAlarmPanel()
            
            if self._serial_baud_rate == 9600 and self.isPowerMaster():
                self.changeBaud(38400)        # This will only succeed if in powerlink mode and the panel is a powermaster

        self.save_working_baud(self._serial_baud_rate)
        #if event_id == AlCondition.PANEL_UPDATE and self.getPanelMode() == AlPanelMode.POWERLINK:
        #    # Powerlink Mode
        #    self.printAllEntities()
        
        isa, _ = self.isSirenActive()
        if event_id == AlCondition.PANEL_UPDATE and isa:
            self.createNotification(AvailableNotifications.SIREN, "Siren is Sounding, Alarm has been Activated" )
        elif event_id == AlCondition.PANEL_RESET:
            self.createNotification(AvailableNotifications.RESET, "The Panel has been Reset" )
        elif event_id == AlCondition.PIN_REJECTED:
            self.createNotification(AvailableNotifications.INVALID_PIN, "The Pin Code has been Rejected By the Panel" )
        elif event_id == AlCondition.DOWNLOAD_TIMEOUT:
            self.createNotification(AvailableNotifications.PANEL_OPERATION, "Panel Data download timeout, Standard Mode Selected" )
        elif event_id == AlCondition.WATCHDOG_TIMEOUT_GIVINGUP:
            if self.getPanelMode() == AlPanelMode.POWERLINK or self.getPanelMode() == AlPanelMode.POWERLINK_BRIDGED:
                self.createNotification(AvailableNotifications.CONNECTION_PROBLEM, "Communication Timeout - Watchdog Timeout too many times within 24 hours. Dropping out of Powerlink" )
            else:
                self.createNotification(AvailableNotifications.CONNECTION_PROBLEM, "Communication Timeout - Watchdog Timeout too many times within 24 hours." )
        elif event_id == AlCondition.WATCHDOG_TIMEOUT_RETRYING:
            self.createNotification(AvailableNotifications.PANEL_OPERATION, "Communication Timeout - Watchdog Timeout, restoring panel connection" )
        elif event_id == AlCondition.NO_DATA_FROM_PANEL:
            self.createNotification(AvailableNotifications.CONNECTION_PROBLEM, "Connection Problem - No data from the panel" )
        elif event_id == AlCondition.COMMAND_REJECTED:
            self.createNotification(AvailableNotifications.ALWAYS, "Operation Rejected By Panel" )

    # This can be called from this module but it is also the callback handler for the connection
    def onPanelChangeHandler(self, event_id: AlCondition | PanelCondition, data : dict):
        """Generate HA Bus Event and Send Notification to Frontend."""
        
        if event_id == AlCondition.PANEL_UPDATE:
            
            if data is not None and PE_NAME in data and data[PE_NAME] >= 0:
                if len(data) == 4 and PE_PARTITION in data:
                    # The panel has partitions
                    partition = data[PE_PARTITION]
                    
                    if self.myPanelEventCoordinator is None:
                        # initialise as a dict, the partition is the key
                        self.myPanelEventCoordinator = {}

                    if not isinstance(self.myPanelEventCoordinator, dict):
                        # if it's the incorrect type then empty it. initialise as a dict, the partition is the key
                        self.myPanelEventCoordinator = {}

                    if partition not in self.myPanelEventCoordinator:
                        self.myPanelEventCoordinator[partition] = PanelEventCoordinator(loop = self.hass.loop, callbackSender = self.sendEvent, logstate_debug = self.logstate_debug)
                    if self.myPanelEventCoordinator[partition].addEvent(pm = self.isPowerMaster(), data = data):
                        self.logstate_debug(f"[onPanelChangeHandler] {partition=}  {data=}")
            
                elif len(data) == 3 and not isinstance(self.myPanelEventCoordinator, dict):
                    # The panel does not have partitions
                    if self.myPanelEventCoordinator is None:
                        self.myPanelEventCoordinator = PanelEventCoordinator(loop = self.hass.loop, callbackSender = self.sendEvent, logstate_debug = self.logstate_debug)
                    if self.myPanelEventCoordinator.addEvent(pm = self.isPowerMaster(), data = data):
                        self.logstate_debug(f"[onPanelChangeHandler] {type(self.myPanelEventCoordinator)}   set to {self.myPanelEventCoordinator}   no partitions")

                elif len(data) == 3 and isinstance(self.myPanelEventCoordinator, dict):
                    #self.logstate_debug(f"[onPanelChangeHandler] {type(self.myPanelEventCoordinator)}   set to {self.myPanelEventCoordinator}   nothing done as message length indicates a single partition but we know there's multiple")
                    for p in range(4):
                        if p in self.myPanelEventCoordinator:
                            if self.myPanelEventCoordinator[p].addEvent(pm = self.isPowerMaster(), data = data):
                                self.logstate_debug(f"[onPanelChangeHandler] {type(self.myPanelEventCoordinator)}   set to {self.myPanelEventCoordinator}   processing event through 1st valid partition which is {p}")
                            break
                else:
                    self.logstate_warning(f"[onPanelChangeHandler] Cannot translate panel event log data {data}")
            else:
                self.logstate_warning(f"[onPanelChangeHandler] Cannot translate panel event log data {data}")
        else:
            self.sendEvent(event_id, data)

    def toBool(self, val: Any) -> bool:
        """Convert value to boolean."""
        if type(val) == bool:
            return val
        elif type(val) == int:
            return val != 0
        elif type(val) == str:
            v = val.lower()
            return not (v == "no" or v == "false" or v == "0")
        self.logstate_warning(f"Unable to decode boolean value {val}    type is {type(val)}")
        return False

    def getSirenTriggerList(self) -> []:
        return self.config.get(CONF_SIREN_SOUNDING, ["Intruder"])

    def getConfigData(self) -> PanelConfig:
        """Create a dictionary full of the configuration data."""

        v = self.config.get(CONF_EMULATION_MODE, available_emulation_modes[0])        
        self.ForceStandardMode = v == available_emulation_modes[1]
        self.DisableAllCommands = v == available_emulation_modes[2]

        if self.DisableAllCommands:
            self.ForceStandardMode = True
        # By the time we get here there are 3 combinations of DisableAllCommands and ForceStandardMode
        #     Both are False --> Try to get to Powerlink 
        #     ForceStandardMode is True --> Force Standard Mode, the panel can still be armed and disarmed
        #     ForceStandardMode and DisableAllCommands are True --> The integration interacts with the panel but commands such as arm/disarm/log/bypass are not allowed
        # The if statement above ensure these are the only supported combinations.

        self.logstate_debug(f"[getConfigData] Emulation Mode {v} so setting ForceStandard to {self.ForceStandardMode}, DisableAllCommands to {self.DisableAllCommands}")

        return {
            AlConfiguration.DownloadCode: self.config.get(CONF_DOWNLOAD_CODE, ""),
            AlConfiguration.ForceStandard: self.ForceStandardMode,
            AlConfiguration.DisableAllCommands: self.DisableAllCommands
            #AlConfiguration.SirenTriggerList: self.config.get(CONF_SIREN_SOUNDING, ["Intruder"])
        }

    async def _checkUserPermission(self, call, perm, entity):
        user = await self.hass.auth.async_get_user(call.context.user_id)
        #self.logstate_debug(f"User check {call.context.user_id=} user={user=}")

        if user is None:
            raise UnknownUser(
                context=call.context,
                entity_id=entity,
                permission=perm,
            )

        if not user.permissions.check_entity(entity, perm):
            raise Unauthorized(
                context=call.context,
                entity_id=entity,
                permission=perm,
            )
    
    def updateConfig(self, conf: dict = None):
        """Update the dictionary full of configuration data."""
        if conf is not None:
            self.config.update(conf)
        cd = self.getConfigData()
        if self.visonicProtocol is not None:
            self.visonicProtocol.updateSettings(cd)
        self._setupSensorDelays()
        self.delayBetweenAttempts = float(self.config.get(CONF_RETRY_CONNECTION_DELAY, 1.0))   # seconds
        self.totalAttempts = int(self.config.get(CONF_RETRY_CONNECTION_COUNT, 1))
        self.logstate_debug(f"[updateConfig] forceKeypad={self.isForceKeypad()}  {self.totalAttempts=}   {self.delayBetweenAttempts=}")
        self._fire_on_change_handlers()

    def onProblem(self, termination : AlTerminationType):
        """Problem Callback for connection disruption to the panel."""

        actionmap = {
            AlTerminationType.EXTERNAL_TERMINATION               : PanelCondition.CONNECTION,
            AlTerminationType.SAME_PACKET_ERROR                  : PanelCondition.CONNECTION,
            AlTerminationType.CRC_ERROR                          : PanelCondition.CONNECTION,
            AlTerminationType.NO_DATA_FROM_PANEL_NEVER_CONNECTED : AlCondition.NO_DATA_FROM_PANEL,
            AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED    : AlCondition.NO_DATA_FROM_PANEL,
            AlTerminationType.NO_POWERLINK_FOR_PERIOD            : PanelCondition.CONNECTION
        }

        statemap = {
            AlTerminationType.EXTERNAL_TERMINATION               : "disconnected",
            AlTerminationType.SAME_PACKET_ERROR                  : "disconnected",
            AlTerminationType.CRC_ERROR                          : "disconnected",
            AlTerminationType.NO_DATA_FROM_PANEL_NEVER_CONNECTED : "neverconnected",
            AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED    : "disconnected",
            AlTerminationType.NO_POWERLINK_FOR_PERIOD            : "unknown"
        }

        reasonmap = {
            AlTerminationType.EXTERNAL_TERMINATION               : "termination",
            AlTerminationType.SAME_PACKET_ERROR                  : "samepacketerror",
            AlTerminationType.CRC_ERROR                          : "crcerror",
            AlTerminationType.NO_DATA_FROM_PANEL_NEVER_CONNECTED : None,
            AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED    : None,
            AlTerminationType.NO_POWERLINK_FOR_PERIOD            : "powerlinkperiodexpired"
        }

        action = actionmap[termination]
        state  = statemap[termination]
        reason = reasonmap[termination]

        # General update trigger
        #    0 is a disconnect, state="disconnected" means initial disconnection and (hopefully) reconnect from an exception (probably comms related)
        if reason is not None:
            self.logstate_debug(f"Visonic has responded to a disconnection, action={action}, state={state} reason={reason}")
            self._fireHAEvent(event_id = action, datadictionary = {"state": state, "reason": reason})

        else:
            self.logstate_debug(f"Visonic has responded to a disconnection, action={action}, state={state}")
            self._fireHAEvent(event_id = action, datadictionary = {"state": state})

        # Visonic has responded to a disconnection, action=NO_DATA_FROM_PANEL, state=neverconnected
        
        self.onPanelChangeHandler(event_id = AlCondition.PUSH_CHANGE, data = {} )  # push through a panel update to the HA Frontend of any changes

        device_type = self.config.get(CONF_DEVICE_TYPE, "")     # This must be set so default is an invalid setting

        if ( (device_type == DEVICE_TYPE_USB or (device_type == DEVICE_TYPE_ETHERNET and self.select_entity_id and valid_entity_id(self.select_entity_id))) and 
             self.visonicProtocol is not None and 
             len(self.connection_baud_list) > 0 and 
             termination in [AlTerminationType.NO_DATA_FROM_PANEL_NEVER_CONNECTED, AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED]
           ):
            # Try the sequence of baud value
            baud = self.connection_baud_list.pop(0)

            s = 'disconnected' if termination == AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED else 'never connected'
            self.logstate_debug(f"No data from panel ({s}) so try a different baud rate {baud},  protocol is {self.visonicProtocol.isrunning}")

            # for the next reconnection.....
            if device_type == DEVICE_TYPE_USB:
                self._serial_baud_rate = baud
                self.hass.loop.create_task(
                    self.async_reconnect_and_restart(
                        allow_comms = self.visonicProtocol.isrunning,
                        force_reconnect = False,
                        allow_restart = True
                    )
                )    # Reconnect comms
            else:
                self.setSelectEntity(str(baud))
                if termination in (
                    AlTerminationType.NO_DATA_FROM_PANEL_DISCONNECTED,
                    AlTerminationType.NO_DATA_FROM_PANEL_NEVER_CONNECTED,
                ):
                    # If it's a disconnection (or never connected) and we can change baud then do a full restart sequence
                    self.panel_disconnection_counter += 1
                    self.hass.loop.create_task(self.async_reconnect_and_restart(allow_comms = False, force_reconnect = False, allow_restart = True))    # Do a full restart sequence (do not allow a simple comms reconnect)

        elif self.totalAttempts == 0:                                                                   # If the user says 0 restart attempts then do not restart at all
            self.logstate_debug(f"    User config explicitly prevents any reconnection attempts, stopping the connection")
            self.hass.loop.create_task(self.async_panel_stop())                                       # stop, do not restart

        else:                                                               # Are we already in the middle of a restart or reconnection
            self.connection_baud_list = self.connection_baud_list_reset.copy()
            self.panel_disconnection_counter += 1
            # onProblem is called after shutdownOperation() has stopped the protocol, so a full restart is required
            self.hass.loop.create_task(self.async_reconnect_and_restart(allow_comms = False, force_reconnect = False, allow_restart = True))

    # pmGetPin: Convert a PIN given as 4 digit string in the PIN PDU format as used in messages to powermax
    def pmGetPin(self, code: str, partition : int):
        """Get code code."""
        #self.logstate_debug("Getting Pin Start")
        psc = self.getPanelStatus(partition)
        alarm_state = map_panel_status_to_ha_status[psc] if psc is not None and psc in map_panel_status_to_ha_status else AlarmControlPanelState.DISARMED
        panelmode = self.getPanelMode()
        forcedKeypad = self.isForceKeypad()
        mycode = None if code is None or code == "" or len(code) != 4 else code
        
        # IsCodeValid, code, showKeypad, code_arm_required
        if psc in [AlPanelStatus.UNKNOWN, AlPanelStatus.USER_TEST, AlPanelStatus.DOWNLOADING]:     
            return False, None, False, True                                                                        # Return invalid as panel not in correct state to do anything
        elif panelmode in [AlPanelMode.UNKNOWN, AlPanelMode.DOWNLOAD, AlPanelMode.STOPPED, AlPanelMode.STARTING, AlPanelMode.MINIMAL_ONLY]:  # 
            return False, None, False, True                                                                        # Return invalid as panel downloading EPROM, stopped or starting
        elif panelmode in [AlPanelMode.STANDARD]:                                                        
            if alarm_state == AlarmControlPanelState.DISARMED:                                          
                if self.isArmWithoutCode():                                                                        #                                                          
                    return True, "0000", False, False                                                              # If the panel can arm without a usercode then we can use 0000 as the usercode --> top row in standard Table
            elif mycode is not None and forcedKeypad:                                                              # Armed and force keypad --> bottom row in Standard Table
                return True, mycode, True, True                                                                    # use keypad so invalidate the return, there should be a valid 4 code code

            if mycode is None:                                            
                return False, None, True, True                                                                     # use keypad to get code

            return True, mycode, False, True                                                                       # code is valid so no keypad needed

        # Here when panelmode in [AlPanelMode.STANDARD_PLUS, AlPanelMode.POWERLINK, AlPanelMode.POWERLINK_BRIDGED]
        if forcedKeypad:
            keypad = not self.isArmWithoutCode() if alarm_state == AlarmControlPanelState.DISARMED else True       # Disarmed: depends on if panel can arm without a code.  Armed: Show keypad
            return True, mycode, keypad, not self.isArmWithoutCode()                                               # Bottom 4 rows of Powerlink Table
                                                                                                             
        return True, mycode, False, False                                                                          # Top 2 rows of Powerlink Table. No need for a keypad when in powerlink.
        
    # pmGetPinSimple: Convert a PIN given as 4 digit string in the PIN PDU format as used in messages to powermax
    #   This is used from the bypass command and the get event log command
    def pmGetPinSimple(self, code: str):
        """Get code code."""
        #self.logstate_debug("Getting Pin Start")
        if code is None or code == "" or len(code) != 4:
            panelmode = self.getPanelMode()
            if panelmode in [AlPanelMode.POWERLINK, AlPanelMode.POWERLINK_BRIDGED, AlPanelMode.STANDARD_PLUS]:
                # Powerlink or StdPlus and so we downloaded the code codes
                return True, None
            else:
                self.logstate_warning(f"Warning: [pmGetPinSimple] Valid 4 digit PIN not found, panelmode is {panelmode}")
                return False, None
        return True, code

    def _populateSensorDictionary(self) -> dict:
        datadict = {}
        #["ready"] = self.isPanelReady(partition)
        datadict["open"] = []
        datadict["bypass"] = []
        datadict["tamper"] = []
        datadict["zonetamper"] = []
        
        for s in self.sensor_list:
            entname = self._zone_entity_id(s.getDeviceID(), BINARY_SENSOR_DOMAIN, s.createFriendlyName(), "_sensor")
            if entname is None:
                self.logstate_debug(f"Zone {s.getDeviceID()} has no binary_sensor entity yet, leaving it out of the payload")
                continue
            if s.isOpen():
                datadict["open"].append(entname)
            if s.isBypass():
                datadict["bypass"].append(entname)
            if s.isTamper() is not None:
                if s.isTamper():
                    datadict["tamper"].append(entname)
            if s.isZoneTamper() is not None:
                if s.isZoneTamper():
                    datadict["zonetamper"].append(entname)
        return datadict

    # This should only be called from within this module.
    #     This is Data Set C
    def _generateBusEventReason(self, event_id: PanelCondition, reason: AlCommandStatus, command: str, message: str, partition : int = None):
        """Generate an HA Bus Event with a Reason Code."""
        datadict = self._populateSensorDictionary()
        #if self.visonicProtocol is not None:
        datadict["command"] = command.title()           
        datadict["reason"] = int(reason)
        datadict["reason_str"] = reason.name.title()
        datadict["message"] = message + " " + messageDictReason[reason]
        if partition is not None:
            datadict[PE_PARTITION] = partition

        self.onPanelChangeHandler(event_id = event_id, data = datadict)

        #self.logstate_debug("[" + message + "] " + messageDictReason[reason])

        if reason != AlCommandStatus.SUCCESS:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, message + " " + messageDictReason[reason])

#    def setX10(self, ident: int, state: AlX10Command):
#        """Send an X10 command to the panel."""
#        if not self.DisableAllCommands:
#            # ident in range 0 to 15, state can be one of "off", "on", "dimmer", "brighten"
#            if self.visonicProtocol is not None:
#                retval = self.visonicProtocol.setX10(ident, state)
#                self._generateBusEventReason(PanelCondition.CHECK_X10_COMMAND, retval, "X10", "Send X10 Command")
#        else:
#            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")


    def isPanelConnected(self) -> bool:
        """Are we connected to the Alarm Panel."""
        # If we are starting up then assume we need a valid code
        #  This is the opposite of code_format as we want to prevent operation during startup
        # Are we just starting up or has there been a problem  and we are disconnected?
        armcode = self.getPanelStatus()
        panelmode = self.getPanelMode()
        if armcode is None or armcode == AlPanelStatus.UNKNOWN or panelmode == AlPanelMode.UNKNOWN:
            # self.logstate_debug("isPanelConnected: code format none as armcode is none (panel starting up or is there a problem?)")
            return False
        return True

    def isCodeRequired(self) -> bool:
        """Determine if a user code is required given the panel mode and user settings."""
        isValidPL, _, _, _ = self.pmGetPin(code = None, partition = 1)
        return not isValidPL;


    # =======================================================================================================
    # =======================================================================================================
    # =======================================================================================================
    # ======== Functions below this are the service calls and the Frontend controls from Home Assistant =====
    # =======================================================================================================
    # =======================================================================================================
    # =======================================================================================================

    async def is_panel_status_set_to(self, call, st : AlPanelStatus, message : str, an : AvailableNotifications):
        armcode = self.getPanelStatus()
        if armcode is None or armcode == AlPanelStatus.UNKNOWN:
            self.createNotification(AvailableNotifications.CONNECTION_PROBLEM, f"Attempt to {message}, check panel connection")
        elif armcode == st:
            return True
        self.createNotification(an, f"Visonic Alarm Panel: Attempt to {message} for panel {self.getPanelID()}, panel needs to be in the {st} state")
        return False

    def _get_panel_entity_id(self) -> str:
        """Return the current entity_id of the main alarm entity, resilient to user renames."""
        runtime_data = getattr(self.entry, "runtime_data", None)
        alarm_ent = getattr(runtime_data, "alarm_entity", None)
        if alarm_ent is not None and getattr(alarm_ent, "entity_id", None):
            return alarm_ent.entity_id
        return Platform.ALARM_CONTROL_PANEL + "." + slugify(self.getAlarmPanelUniqueIdent())

    async def check_the_basics(self, call, message : str) -> bool:
        """Common Service call."""
        if not self.DisableAllCommands:
            # Commands are enabled
            self.logstate_debug(f"Received {message} request")
            if self.isPanelConnected():
                # The panel is connected and is in a known state
                if call.context.user_id:
                    # Check security permissions (that this user has access to the alarm panel entity)
                    await self._checkUserPermission(call, POLICY_READ, self._get_panel_entity_id())
                self.logstate_debug(f"Received {message} request - user approved")
                if isinstance(call.data, dict):
                    # call data is a dictionary
                    return True
                else:
                    self.logstate_warning(f"Not making {message} request {type(call.data)} {call.data}")
                    self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")
            else:
                self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Error in sending {message} Command, not sent to panel")
        else:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")
        return False

    def decode_code_from_call_data(self, call, message : str, cond : PanelCondition) -> tuple[bool, str]:
        code = None
        if ATTR_CODE in call.data:
            code = call.data[ATTR_CODE]
            # If the code is defined then it must be a 4 digit string
            if len(code) > 0 and not re.search(PIN_REGEX, code):
                self._generateBusEventReason(cond, AlCommandStatus.FAIL_INVALID_CODE, message, f"{message} Request")
                return False, ""
        pcode = self.decode_code_from_dict_or_str(code)
        isValidPL, code = self.pmGetPinSimple(code = pcode)
        if isValidPL:
            return True, code
        self._generateBusEventReason(cond, AlCommandStatus.FAIL_INVALID_CODE, message, f"{message} Request")
        return False, ""

    def decode_code_from_dict_or_str(self, data : str | dict | None) -> str:
        """Decode the alarm code."""
        if data is not None:
            if type(data) == str:
                if len(data) == 4:
                    return data
            elif type(data) is dict:
                if "code" in data:
                    if len(data["code"]) == 4:
                        return data["code"]
        return ""

    def dump_dict(self, d):
        for key in d:
            self.logstate_debug(f"  {key} = {d[key]}")

    async def decode_entity(self, call, ent_type : str, message : str, an : AvailableNotifications) -> tuple[int | None, str | None]:
        # Get the Entity from the call
        if ATTR_ENTITY_ID in call.data:
            eid = str(call.data[ATTR_ENTITY_ID])
            if not eid.startswith(ent_type + "."):
                eid = ent_type + "." + eid
            if valid_entity_id(eid):
                # Its a valid entity
                if call.context.user_id:
                    # Check security permissions (that this user has access to the target entity)
                    await self._checkUserPermission(call, POLICY_CONTROL, eid)
                mybpstate = self.hass.states.get(eid)
                if mybpstate is not None:
                    # Get the 2 attributes of the entity: panel number and device number
                    if DEVICE_ATTRIBUTE_NAME in mybpstate.attributes and PANEL_ATTRIBUTE_NAME in mybpstate.attributes:
                        devid = mybpstate.attributes[DEVICE_ATTRIBUTE_NAME]
                        panel = mybpstate.attributes[PANEL_ATTRIBUTE_NAME]
                        if panel == self.getPanelID(): # This should be done in __init__ but check again to make sure as its a critical operation
                            return devid, eid
                        else:
                            self.createNotification(an, f"Attempt to {message} for panel {self.getPanelID()}, device {devid} but entity {eid} not connected to this panel")
                    else:
                        self.createNotification(an, f"Attempt to {message} for panel {self.getPanelID()}, incorrect entity {eid}")
                else:
                    self.createNotification(an, f"Attempt to {message} for panel {self.getPanelID()}, unknown device state for entity {eid}")
            else:
                self.createNotification(an, f"Attempt to {message} for panel {self.getPanelID()}, invalid entity {eid}")
        else:
            self.createNotification(an, f"Attempt to {message} for panel {self.getPanelID()} but entity not defined")
        return None, None

    async def async_service_panel_eventlog(self, call):
        """Service call to retrieve the event log from the panel. This currently just gets dumped in the HA log file."""
        if self.visonicProtocol is not None:
            if await self.check_the_basics(call, "event log"):
                isValidPL, code = self.decode_code_from_call_data(call, "EventLog", PanelCondition.CHECK_EVENT_LOG_COMMAND)
                if isValidPL:
                    self.logstate_debug("Sending event log request to panel")
                    retval = self.visonicProtocol.getEventLog(code)
                    self._generateBusEventReason(PanelCondition.CHECK_EVENT_LOG_COMMAND, retval, "EventLog", "Event Log Request")
            # The check_the_basics and decode_code_from_call_data functions send a failure notification so no need to here

    def getJPG(self, ident: int, count: int) -> int:
        """Send a request to get the jpg images from a camera."""
        if not self.DisableAllCommands:
            # ident in range 1 to 64
            if self.visonicProtocol is not None:
                return self.visonicProtocol.getJPG(ident, count)
            return AlCommandStatus.FAIL_PANEL_NO_CONNECTION
        self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, "Visonic Alarm Panel: Panel Commands Disabled")
        return AlCommandStatus.FAIL_USER_CONFIG_PREVENTED

    async def async_service_sensor_image(self, call):
        """Service call to bypass a sensor in the panel."""
        if await self.check_the_basics(call, "sensor image"):
            devid, eid = await self.decode_entity(call, Platform.IMAGE, "retrieve sensor image", AvailableNotifications.IMAGE_PROBLEM)
            if devid is not None and devid >= 1 and devid <= 64:
                self.getJPG(devid, 11)  # The 11 is the number of images to retrieve but it doesnt work
            elif eid is not None:
                self.createNotification(AvailableNotifications.IMAGE_PROBLEM, f"Attempt to retrieve sensor image for panel {self.getPanelID()}, entity {eid} not found")
            else:
                self.createNotification(AvailableNotifications.IMAGE_PROBLEM, f"Attempt to retrieve sensor image for panel {self.getPanelID()}, entity not found")
        # The check_the_basics function sends a failure notification so no need to here

    def sendBypass(self, devid: int, bypass: bool, code: str) -> AlCommandStatus:
        """Send the bypass command to the panel."""
        if not self.DisableAllCommands:
            if self.visonicProtocol is not None:
                if self.toBool(self.config.get(CONF_ENABLE_SENSOR_BYPASS, False)):
                    dpin = self.decode_code_from_dict_or_str(code)
                    isValidPL, code = self.pmGetPinSimple(code = dpin)
                    if isValidPL:
                        # The device id in the range 1 to N
                        retval = self.visonicProtocol.setSensorBypassState(devid, bypass, code)
                        #retval = AlCommandStatus.FAIL_INVALID_CODE
                    else:
                        retval = AlCommandStatus.FAIL_INVALID_CODE
                else:
                    retval = AlCommandStatus.FAIL_USER_CONFIG_PREVENTED
            else:
                retval = AlCommandStatus.FAIL_PANEL_NO_CONNECTION

            self._generateBusEventReason(PanelCondition.CHECK_BYPASS_COMMAND, retval, "Bypass" if bypass else "Re-Arm", f"Sensor { "Bypass" if bypass else "Re-Arm" } State")
            return retval
        else:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")
        return AlCommandStatus.FAIL_USER_CONFIG_PREVENTED

    def sendX10(self, devid: int, command : AlX10Command) -> AlCommandStatus:
        """Send the x10 command to the panel."""
        if not self.DisableAllCommands:
            if self.visonicProtocol is not None:
                retval = self.visonicProtocol.setX10(devid, command)
            else:
                retval = AlCommandStatus.FAIL_PANEL_NO_CONNECTION
            self._generateBusEventReason(PanelCondition.CHECK_X10_COMMAND, retval, "X10", "Send X10 Command")
            return retval
        else:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")
        return AlCommandStatus.FAIL_USER_CONFIG_PREVENTED

    async def async_service_sensor_bypass(self, call):
        """Service call to bypass a sensor in the panel."""
        if await self.check_the_basics(call, "sensor bypass"):
            if await self.is_panel_status_set_to(call, AlPanelStatus.DISARMED, "sensor bypass", AvailableNotifications.BYPASS_PROBLEM):
                isValidPL, code = self.decode_code_from_call_data(call, "SensorBypass", PanelCondition.CHECK_BYPASS_COMMAND)
                if isValidPL:
                    devid, eid = await self.decode_entity(call, Platform.BINARY_SENSOR, "bypass a sensor", AvailableNotifications.BYPASS_PROBLEM)
                    if devid is not None and devid >= 1 and devid <= 64:
                        bypass: bool = False
                        if ATTR_BYPASS in call.data:
                            bypass = call.data[ATTR_BYPASS]

                        if bypass:
                            self.logstate_debug("Attempting to bypass sensor device id = %s", str(devid))
                        else:
                            self.logstate_debug("Attempting to restore (arm) sensor device id = %s", str(devid))
                        self.sendBypass(devid, bypass, code)
                    else:
                        self.createNotification(AvailableNotifications.BYPASS_PROBLEM, f"Attempt to bypass sensor for panel {self.getPanelID()}, incorrect device {devid} for entity {eid}")
        # The check_the_basics, is_panel_status_set_to and decode_code_from_call_data functions send a failure notification so no need to here

    async def async_service_panel_zoneinfo(self, call):
        """Service call get open zones in the panel."""
        sensors = []
        x10 = []
        open = []
        bypass = []
        battery = []
        status = False
        if await self.check_the_basics(call, "panel open zones"):
            status = True
            for sensor in self.sensor_list:
                entname = self._zone_entity_id(sensor.getDeviceID(), BINARY_SENSOR_DOMAIN, sensor.createFriendlyName(), "_sensor")
                if entname is None:
                    self.logstate_debug(f"Zone {sensor.getDeviceID()} has no binary_sensor entity yet, leaving it out of the response")
                    continue
                sensors.append(entname)
                if sensor.isOpen():
                    open.append(entname)
                if sensor.isBypass():
                    bypass.append(entname)
                if sensor.isLowBattery():
                    battery.append(entname)
            for x in self.x10_list:
                entname = self._zone_entity_id(x.getDeviceID(), SWITCH_DOMAIN, x.createFriendlyName(), "_switch")
                if entname is None:
                    self.logstate_debug(f"X10 device {x.getDeviceID()} has no switch entity yet, leaving it out of the response")
                    continue
                x10.append(entname)
            self.logstate_debug(f"Get Panel zones: {open=}    {bypass=}")
        return { "valid": status,
                 "sensors": sensors,
                 "batterylow" : battery,
                 "open" : open,
                 "bypass": bypass,
                 "switches": x10
               }

    def sendCommand(self, message : str, command : AlPanelCommand, code : str, partitions : set | None = None) -> bool:   # the return value indicates whether any sensors needed to be bypassed
        """Send an arm/disarm command. ``partitions`` defaults to all of them.

        ``None`` means "all partitions"; the logic below already treats it that way, so
        the mutable default is not needed.
        """
        if not self.DisableAllCommands:
            codeRequired = self.isCodeRequired()
            if (codeRequired and code is not None) or not codeRequired:
                pcode = self.decode_code_from_dict_or_str(code) if codeRequired or (code is not None and len(code) > 0) else ""
                if self.visonicProtocol is not None:
                    target_partition = min(partitions) if partitions else 1
                    isValidPL, code, _, _ = self.pmGetPin(code = pcode, partition = target_partition)

                    if command in [AlPanelCommand.DISARM, AlPanelCommand.ARM_HOME, AlPanelCommand.ARM_AWAY, AlPanelCommand.ARM_HOME_INSTANT, \
                                   AlPanelCommand.ARM_AWAY_INSTANT, AlPanelCommand.ARM_HOME_BYPASS, AlPanelCommand.ARM_AWAY_BYPASS]:

                        self.logstate_debug(f"Send command to Visonic Alarm Panel: {command}")

                        if isValidPL:
                            if (command == AlPanelCommand.DISARM and self.isRemoteDisarm()) or (
                                command != AlPanelCommand.DISARM and self.isRemoteArm()):
                                didBypassSensor = False
                                if command in [AlPanelCommand.ARM_HOME_BYPASS, AlPanelCommand.ARM_AWAY_BYPASS]:
                                    command = AlPanelCommand.ARM_HOME if command == AlPanelCommand.ARM_HOME_BYPASS else AlPanelCommand.ARM_AWAY
                                    # determine which sensors are open and not already bypassed (and in this partiton if partitions are enabled)
                                    sl = set()
                                    if partitions is None or self.getPartitionsInUse() is None:
                                        self.logstate_debug(f"         Checking sensor bypass for single panel")
                                        for s in self.sensor_list:
                                            # if the sensor is not already bypassed, and is currently open
                                            if not s.isBypass() and s.isOpen():
                                                sl.add(s.getDeviceID())   # sl is a set so no repetition
                                    else:
                                        part = partitions & self.getPartitionsInUse() # set intersection
                                        self.logstate_debug(f"         Checking sensor bypass for partition {part}")
                                        for p in part:
                                            for s in self.sensor_list:
                                                # if the sensor is in the partition p, and not already bypassed, and is currently open
                                                self.logstate_debug(f"              Checking sensor bypass {p=} {s.getPartition()=} {s.isBypass()=} {s.isOpen()=}")
                                                if p in s.getPartition() and not s.isBypass() and s.isOpen():
                                                    sl.add(s.getDeviceID())   # sl is a set so no repetition

                                    if len(sl) > 0:
                                        self.logstate_debug(f"         Attempting to first bypass this sensor list: {sl}")
                                        retval = self.visonicProtocol.setSensorBypassState(sl, True, code)
                                        if retval != AlCommandStatus.SUCCESS:
                                            self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, retval , command.name, "Request Arm/Disarm")
                                            return False
                                        didBypassSensor = True
                                    else:
                                        self.logstate_debug(f"         No sensors to bypass so not sending bypass command first")
                                    
                                retval = self.visonicProtocol.requestPanelCommand(command, code, partitions)

                                # Arming and Disarming may change the bypass state of the sensors, so get an update
                                self.logstate_debug(f"         Requesting sensor bypass update")
                                self.visonicProtocol.requestSensorBypassStateUpdate()

                                # None is a valid "no specific partition" input, so the reason
                                # carries a partition only when exactly one was requested.
                                commissioned = sorted(partitions) if partitions is not None else []
                                self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, retval, command.name, "Request Arm/Disarm", commissioned[0] if len(commissioned) == 1 else None)
                                return didBypassSensor
                            else:
                                self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, AlCommandStatus.FAIL_USER_CONFIG_PREVENTED , command.name, "Request Arm/Disarm")
                        else:
                            self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, AlCommandStatus.FAIL_INVALID_CODE, command.name, "Request Arm/Disarm")

                    elif self.visonicProtocol.isPowerMaster() and (command in [AlPanelCommand.MUTE, AlPanelCommand.TRIGGER, AlPanelCommand.FIRE, AlPanelCommand.EMERGENCY, AlPanelCommand.PANIC]):
                        if isValidPL:
                            self.logstate_debug(f"Send command to Visonic Alarm Panel: {command}")
                            retval = self.visonicProtocol.requestPanelCommand(command, code, None)
                            self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, retval, command.name, "Request PowerMaster Panel Command")
                        else:
                            self._generateBusEventReason(PanelCondition.CHECK_ARM_DISARM_COMMAND, AlCommandStatus.FAIL_INVALID_CODE, command.name, "Request PowerMaster Panel Command")
                    else:
                        self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Error in sending {message} Command, not sent to panel")
                else:
                    self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Error in sending {message} Command, not sent to panel")
            else:
                self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Error in sending {message} Command, either an alarm code is required or the panel is not in a valid mode")
        else:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")
        return False       
       
    async def async_service_panel_command(self, call) -> bool:
        """Service call to send an arm/disarm command to the panel."""
        if await self.check_the_basics(call, "command"):
            isValidPL, code = self.decode_code_from_call_data(call, "PanelCommand", PanelCondition.CHECK_ARM_DISARM_COMMAND)
            if isValidPL:
                eid = str(call.data.get(ATTR_ENTITY_ID, "unknown"))
                try:
                    if CONF_COMMAND in call.data:
                        command = call.data[CONF_COMMAND]
                        command_e = AlPanelCommand.value_of(command.upper());
                        self.logstate_debug(f"[service_panel_command]   Sending Command: {command_e}  from raw string: {command}")
                        didBypassSensor = False
                        if self.getPartitionsInUse() is None or ATTR_ENTITY_ID not in call.data:
                            didBypassSensor = self.sendCommand(f"Alarm Service Call {command_e}", command_e, code)  # No partition so default to all of them
                        else:
                            # Not ideal but parse the entity name to get the partition number on the end
                            eid = str(call.data[ATTR_ENTITY_ID])
                            if PE_PARTITION in eid:
                                p = int(eid[-1:])
                                didBypassSensor = self.sendCommand(f"Alarm Service Call {command_e}", command_e, code, { p } )  # set the partition
                            else:
                                # This is an error as there are partitions defined and so the word "partition" should be in the name
                                didBypassSensor = self.sendCommand(f"Alarm Service Call {command_e}", command_e, code)  # No partition so default to all of them
                        # only if the command has not included a possible bypass
                        return didBypassSensor
                    self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Attempt to send command to panel {self.getPanelID()}, command not set for entity {eid}")
                except Exception as ex:
                    self.logstate_warning(f"Not making command request. Exception {ex}")
                    self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Attempt to send command to panel {self.getPanelID()}, command not set for entity {eid} due to an Exception")
        # The check_the_basics and decode_code_from_call_data functions send a failure notification so no need to here
        return False

    def sendX10Command(self, devid: int, command : AlX10Command):
        """Send a request to set the X10 device """
        if not self.DisableAllCommands:
            self.sendX10(devid, command)
        else:
            self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Visonic Alarm Panel: Panel Commands Disabled")

    async def service_panel_x10(self, call):
        """Service call to set an x10 device in the panel."""
        if await self.check_the_basics(call, "x10 command"):
            devid, eid = await self.decode_entity(call, Platform.SWITCH, "x10 switch command", AvailableNotifications.X10_PROBLEM) # ************************************************************************************************
            if devid is not None and devid >= 1 and devid <= 16:
                if CONF_X10_COMMAND in call.data:
                    command = call.data[CONF_X10_COMMAND]
                    command_x = AlX10Command.value_of(command.upper());
                    self.logstate_debug(f"   X10 Command {command}   {command_x}")
                    self.sendX10Command(devid, command_x)
                else:
                    self.createNotification(AvailableNotifications.COMMAND_NOT_SENT, f"Attempt to set X10 device for panel {self.getPanelID()}, command not set for entity {eid}")
            else:
                self.createNotification(AvailableNotifications.X10_PROBLEM, f"Attempt to set X10 device for panel {self.getPanelID()}, incorrect device {devid} for entity {eid}")
        # The check_the_basics function sends a failure notification so no need to here

    # =======================================================================================================
    # =======================================================================================================
    # =======================================================================================================
    # ======== Functions below this make the connection to the panel and manage restarts etc ================
    # =======================================================================================================
    # =======================================================================================================
    # =======================================================================================================

    # When the connection is closed the connection protocol handler calls this after closing the transport
    def connection_lost(self, exc):
        _LOGGER.debug(f"[Client connection_lost] will reconnect if allowed by the user config")
        self.hass.loop.create_task(self.async_reconnect_and_restart(allow_comms = True, force_reconnect = False, allow_restart = True)) # Try a simple reconnect but only if user config allows

    # Create a connection using asyncio using an ip and port
    async def async_create_tcp_visonic_connection(self, vp : VisonicProtocol, address, port):
        """Create Visonic manager class, returns tcp transport coroutine."""
        return await async_create_tcp_connection(self.hass, vp, self, address, port)

    # Create a connection using asyncio through a linux port (usb or rs232)
    async def async_create_usb_visonic_connection(self, vp : VisonicProtocol, path, baud):
        """Create Visonic manager class, returns rs232 transport coroutine."""
        return await async_create_usb_connection(self.hass, vp, self, path, baud)

    async def _async_connect_comms(self) -> bool:
        """Create the comms connection to the alarm panel."""
        await self._stopCommsTask()
        # Connect in the way defined by the user in the config file, ethernet or usb
        if self.visonicProtocol is not None:
            self.visonicProtocol.resetVariablesForNewConnection()
            # Get Visonic specific configuration.
            device_type = self.config.get(CONF_DEVICE_TYPE, "")     # This must be set so default is an invalid setting
            self.logstate_debug("Comms Device Type is %s", device_type)
            if device_type == DEVICE_TYPE_ETHERNET:
                host = self.config.get(CONF_HOST, "127.0.0.1")
                port = self.config.get(CONF_PORT, 0)
                self.cvp = await self.async_create_tcp_visonic_connection(vp=self.visonicProtocol, address=host, port=port)
            elif device_type == DEVICE_TYPE_USB:
                path = self.config.get(CONF_PATH, "COM0")
                self.cvp = await self.async_create_usb_visonic_connection(vp=self.visonicProtocol, path=path, baud=self._serial_baud_rate)
            return self.cvp is not None
        return False

    async def _stopCommsTask(self):
        if self.cvp is not None:
            self.cvp.close()
            # Give a delay before connecting again, but also set to None in case anythin else runs in the meantime
            self.cvp = None
            await asyncio.sleep(1.0)

    async def async_reconnect_and_restart(self, force_reconnect : bool, allow_comms : bool, allow_restart : bool) -> bool:
        if self._unloading:
            return False

        async def _async_panel_restart():
            try:
                # Deschedule point to allow other threads to complete
                await asyncio.sleep(0.0)
                # Deschedule point to allow other threads to complete
                await asyncio.sleep(0.0)
                if self._unloading:
                    return
                if self.SystemStarted:
                    # If not already stopped, then stop the integrations connection to the panel
                    self.logstate_debug("........... _async_panel_restart, stopping panel interaction")
                    await self.async_panel_stop(killRestart = False)  # this should set self.SystemStarted to False

                self.logstate_debug("........... _async_panel_restart, attempting reconnection")
                await self.async_connect(force=force_reconnect and self.totalAttempts == 0)

            except Exception as ex:
                # Do not cause a full Home Assistant Exception, keep it local here
                self.logstate_warning(f"........... _async_panel_restart, caused exception {ex}")
            finally:
                self.doingRestart = None

        if not self.alreadyDoingThisFunction:
            epicfail = False
            self.alreadyDoingThisFunction = True
            try:
                if self.totalAttempts > 0 or force_reconnect:                  # If the user says 0 restart attempts then do not restart at all
                    if self.doingRestart is None:
                        if self.SystemStarted:
                            self.logstate_debug(f"Setting up panel reconnection to Visonic Panel {self.getPanelID()}")
                            if (
                                allow_comms
                                and self.visonicProtocol is not None
                                and self.visonicProtocol.isrunning
                                and await self._async_connect_comms()
                            ):
                                self.logstate_debug(f"Setting up panel reconnection success to Visonic Panel {self.getPanelID()}")
                                self._fireHAEvent(event_id = PanelCondition.CONNECTION, datadictionary = {"state": "connected", "attempt": 1})
                            elif self.doingRestart is None:                        # Check doingRestart again as it could have changed
                                if allow_restart or force_reconnect:               # if the simple reconnect fails then optionally do a restart,
                                    self.logstate_debug(f"Doing a Full Restart to Visonic Panel {self.getPanelID()}")
                                    self.doingRestart = self.hass.async_create_task(_async_panel_restart())    # do restart
                                else:
                                    self.logstate_debug(f"Setting up panel reconnection failed to Visonic Panel {self.getPanelID()}. Restart not allowed in this context.")
                                    epicfail = True
                            else:
                                self.logstate_debug(f"Setting up panel reconnection failed to Visonic Panel {self.getPanelID()}. And a Restart is in progress.")
                        elif allow_restart or force_reconnect:
                            self.logstate_debug(f"System stopped, doing a Full Restart to Visonic Panel {self.getPanelID()}")
                            self.doingRestart = self.hass.async_create_task(_async_panel_restart())
                        else:
                            self.logstate_info(f"Sorry, a simple Reconnection is not possible to Visonic Panel {self.getPanelID()} as system has stopped and restart is not allowed")
                            epicfail = True
                    else:
                        self.logstate_debug(f"Not Setting up panel reconnection, already doing Restart to Visonic Panel {self.getPanelID()}")
                else:
                    self.logstate_info(f"Sorry, a simple Reconnection is not possible to Visonic Panel {self.getPanelID()} user specified 0 reconnect attempts")
                    epicfail = True
            finally:
                self.alreadyDoingThisFunction = False
            if epicfail:
                self.logstate_debug(f"   Epic Fail, stopping connection to Visonic Panel {self.getPanelID()}")
                await self.async_panel_stop()

            return True   # Did something
        return False      # Did nothing
    async def async_service_panel_reconnect(self, call = None):
        """Service call to re-connect the comms connection."""
        # This is callable from frontend and checks user permission
        try:
            if call is not None:
                if call.context.user_id:
                    #self.logstate_debug(f"Checking user information for permissions: {call.context.user_id}")
                    # Check security permissions (that this user has access to the alarm panel entity)
                    await self._checkUserPermission(call, POLICY_CONTROL, self._get_panel_entity_id())
            await self.async_reconnect_and_restart(allow_comms = True, force_reconnect = True, allow_restart = False)
        except Exception as ex:
            # Do not cause a full Home Assistant Exception, keep it local here
            self.logstate_warning(f"........... async_service_panel_reconnect, caused exception {ex}")

    async def async_panel_stop(self, killRestart : bool = True, unloading : bool = False) -> bool:
        """Service call to stop the connection."""

        success = True
        if unloading:
            self._unloading = True
        try:
            # If there's an ongoing restart then terminate it even if SystemStarted is False
            if killRestart and self.doingRestart is not None:
                self.logstate_debug("........... _kill_restart, there is already an ongoing restart so stopping it")
                try:
                    self.doingRestart.cancel()
                    await asyncio.gather(self.doingRestart, return_exceptions=True)
                except Exception as ex:
                    self.logstate_debug("...........             Caused an exception")
                    self.logstate_debug(f"                           {ex}")
                self.doingRestart = None
                self.logstate_debug("........... _kill_restart,                  ............... Ongoing Restart has been stopped")

            if self.SystemStarted:
                # stop the usb/ethernet comms with the panel
                await self._stopCommsTask()

                # Close down the tasks within the event coordinators
                if self.myPanelEventCoordinator is not None:
                    if isinstance(self.myPanelEventCoordinator, dict):
                        for key, value in self.myPanelEventCoordinator.items():
                            if isinstance(value, PanelEventCoordinator):
                                value.close()
                            else:
                                self.logstate_debug(f"........... async_panel_stop, self.myPanelEventCoordinator of unknown value type {type(value)}")
                    elif isinstance(self.myPanelEventCoordinator, PanelEventCoordinator):
                        self.myPanelEventCoordinator.close()
                    else:
                        self.logstate_debug(f"........... async_panel_stop, self.myPanelEventCoordinator of unknown type {type(self.myPanelEventCoordinator)}")

                # Shutdown the protocol handler and any tasks it uses
                if self.visonicProtocol is not None:
                    self.logstate_debug("........... Shutting down Visonic Protocol Handler")
                    self.visonicProtocol.shutdownOperation()

            # Reset connection state while preserving live entity subscriptions so reconnects rebind cleanly
            self.logstate_debug("........... Initialising Client Variables to default to prevent any further interaction")
            self._initialise(preserve_entities=True)
            # Notify existing entities so they transition cleanly to unavailable while disconnected
            self._fire_on_change_handlers()
            self._notify_entities_disconnected()
        except Exception as ex:
            # Do not cause a full Home Assistant Exception, keep it local here
            self.logstate_warning(f"........... async_panel_stop, caused exception {ex}")
        return success


    def killMyDispatchers(self, entry: VisonicConfigEntry):
        for p in PLATFORMS:
            d = entry.runtime_data.dispatchers.get(p, None)
            if d is not None:
                d()
                entry.runtime_data.dispatchers[p] = None
                _LOGGER.debug(f"[killMyDispatchers]  {p=}  Success")
            else:
                _LOGGER.debug(f"[killMyDispatchers]  {p=}  Not Done")
        # Reset persistent entity tracking only when platforms are actually unloaded
        self.onChangeHandler.clear()
        self._createdAlarmPanel = False
        self._created_sensor_ids.clear()
        self._created_switch_ids.clear()
        self._sensor_entities.clear()
        self._switch_entities.clear()
        self.image_list.clear()
        self.image_button_list.clear()
        self.zone_measurement_sensors.clear()
        self.panel_entity_name.clear()
        # Reset the run time data parameters, keep client (and the dispatchers are all kept but set to None above)
        entry.runtime_data.alarm_entity = None
        entry.runtime_data.partition_entities.clear()
        entry.runtime_data.sensors = list()


#    async def wait_for_entry_loaded(self, entry_id, timeout=30):
#        """
#        Wait until a config entry is loaded or timeout is reached.
#        :param entry_id: The entry_id of the config entry
#        :param timeout: Maximum time to wait in seconds
#        :return: True if loaded, False if timeout or entry not found
#        """
#        config_entry = self.hass.config_entries.async_get_entry(entry_id)
#        if config_entry is None:
#            self.logstate_debug(f"Config entry {entry_id} not found")
#            return False
#
#        total_wait = 0
#        poll_interval = 0.5  # seconds
#
#        while config_entry.state != ConfigEntryState.LOADED:
#            await asyncio.sleep(poll_interval)
#            total_wait += poll_interval
#
#            # Refresh entry in case state changed
#            config_entry = self.hass.config_entries.async_get_entry(entry_id)
#
#            if total_wait >= timeout:
#                self.logstate_debug(f"Timeout waiting for config entry {entry_id} to load")
#                return False
#
#        self.logstate_debug(f"Config entry {entry_id} is loaded ✅")
#        return True

    async def async_connect(self, force=True) -> bool:
        """Connect to the alarm panel using the pyvisonic library."""

        async def _async_panel_start(force=False) -> bool:
            """Service call to start the connection."""
            self.logstate_debug(f"_async_panel_start, connecting   ... {force=}   {self.totalAttempts=}")

            try:
                attemptCounter = 0
                notified_problem = False
                while not self._unloading and (force or self.totalAttempts > 0):
                    self.logstate_debug(f"........... connection attempt {attemptCounter + 1} of {1 if (force and self.totalAttempts == 0) else self.totalAttempts}{'     (with no future reconnections)' if (force and self.totalAttempts == 0) else ''}")
                    if await self._async_connect_comms():
                        # Connection to the panel has been initially successful
                        self.logstate_debug("........... connection made")

                        if self.entry.runtime_data.alarm_entity is None:
                            if self.DisableAllCommands:
                                self.logstate_debug("Creating Main Sensor Entity to report state for Alarm indications")
                                await self._setupVisonicEntity(SENSOR_DOMAIN, True)
                            else:
                                self.logstate_debug("Creating Main Alarm Panel Entity to report state")
                                await self._setupVisonicEntity(ALARM_PANEL_DOMAIN, True)

                        self._fireHAEvent(event_id = PanelCondition.CONNECTION, datadictionary = {"state": "connected", "attempt": attemptCounter + 1})
                        return True
                    # Failed so set up for next loop around
                    self._fireHAEvent(event_id = PanelCondition.CONNECTION, datadictionary = {"state": "failedattempt", "attempt": attemptCounter + 1})
                    attemptCounter += 1
                    force = False

                    if self.totalAttempts <= 0:
                        break

                    if attemptCounter >= self.totalAttempts and not notified_problem:
                        notified_problem = True
                        self._fire_on_change_handlers()
                        self._notify_entities_disconnected()
                        self.createNotification(
                            AvailableNotifications.CONNECTION_PROBLEM,
                            f"Failed to connect into Visonic Alarm Panel {self.getPanelID()}. Will keep retrying in the background."
                        )

                    import random
                    base_delay = max(5.0, float(self.delayBetweenAttempts))
                    backoff_delay = min(base_delay * (2 ** min(attemptCounter - 1, 4)), 600.0)
                    jittered_delay = max(1, int(round(backoff_delay * random.uniform(0.85, 1.15))))
                    self.logstate_debug(f"........... connection attempt delay {jittered_delay} seconds (attempt {attemptCounter})")
                    try:
                        for i in range(jittered_delay):
                            await asyncio.sleep(1.0)
                            if self._unloading or self.visonicProtocol is None:
                                # The connection has been stopped
                                return False
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        self.logstate_debug("........... connection attempt delay exception")
                    if self._unloading or self.visonicProtocol is None:
                        # The connection has been stopped
                        return False

                await self.async_panel_stop()

                if not notified_problem:
                    self.createNotification(
                        AvailableNotifications.CONNECTION_PROBLEM,
                        f"Failed to connect into Visonic Alarm Panel {self.getPanelID()}. Check Your Network and the Configuration Settings."
                    )
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                # Do not cause a full Home Assistant Exception, keep it local here
                self.logstate_warning(f"........... _async_panel_start, caused exception {ex}")

            return False

        if self.SystemStarted:
            self.logstate_warning("Request to Start and the integraion is already running and connected")
        else:
            self.visonicProtocol = None
            try:
                #self.logstate_debug(f"[async_connect]       async_forward_entry_setups")
                # Call this before connecting to the panel to set up the platforms
                
                #try:
                #    with contextlib.suppress(ValueError):
                #        self.logstate_debug(f"[async_connect] Client connecting.....      async_forward_entry_setups")
                #        loaded = await self.wait_for_entry_loaded(self.getEntryID(), 10)
                #        if loaded:
                #            await self.hass.config_entries.async_forward_entry_setups(self.entry, PLATFORMS)
                #            self.logstate_debug(f"[async_connect] Client connecting.....      async_forward_entry_setups done")
                #        else:
                #            self.logstate_debug(f"[async_connect] Client connecting.....      Entry not loaded")  # do nothing!
                #            return False
                #except ValueError:
                #    self.logstate_debug(f"[async_connect] Client connecting.....      Trapped ValueError Setups")  # do nothing!
                #    return False

                self.visonicProtocol = VisonicProtocol(panelConfig=self.getConfigData(), panel_id=self.panelident, loop=self.hass.loop)

                self.logstate_debug("Client connecting.....")
                if await _async_panel_start(force=force):
                    if self.visonicProtocol is not None:
                        self.visonicProtocol.onPanelChange(self.onPanelChangeHandler)
                        self.visonicProtocol.onPanelLog(self.process_panel_event_log)
                        self.visonicProtocol.onProblem(self.onProblem)
                        self.visonicProtocol.onNewSensor(self.onNewSensor)
                        self.visonicProtocol.onNewSwitch(self.onNewSwitch)
                        ## Establish a callback to stop the component when the stop event occurs (register only once)
                        if not self._stop_listener_registered:
                            self._stop_listener_registered = True

                            async def _on_ha_stop(_event) -> None:
                                await self.async_panel_stop(killRestart=True, unloading=True)

                            self.entry.async_on_unload(
                                self.hass.bus.async_listen_once(
                                    EVENT_HOMEASSISTANT_STOP, _on_ha_stop
                                )
                            )
                        # Record that we have started the system
                        self.SystemStarted = True
                        self._fire_on_change_handlers()
                        return True

                if self.visonicProtocol is not None:
                    self.visonicProtocol.shutdownOperation()
                    self._initialise(preserve_entities=True)
                    self._fire_on_change_handlers()
                    self._notify_entities_disconnected()
                else:
                    self.logstate_debug(f"........... connection unsuccessful, assume that integration has been unloaded by user (and therefore async_panel_stop has been called)")
                    
            except (ConnectTimeout, HTTPError) as ex:
                self.createNotification(
                    AvailableNotifications.CONNECTION_PROBLEM,
                    f"Visonic Panel Connection Error: {ex}<br />You will need to restart hass after fixing.")

        if not self.SystemStarted and self.visonicProtocol is not None:
            self.logstate_debug("........... Shutting Down Protocol")
            self.visonicProtocol.shutdownOperation()
            self._initialise(preserve_entities=True)
            self._fire_on_change_handlers()
            self._notify_entities_disconnected()
        return False

