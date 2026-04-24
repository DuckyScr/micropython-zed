use schemars::JsonSchema;
use serde::Deserialize;
use zed::settings::ContextServerSettings;
use zed_extension_api::{
    self as zed, serde_json, Command, ContextServerConfiguration, ContextServerId, Project, Result,
};

#[derive(Debug, Deserialize, JsonSchema)]
struct MicroPythonSettings {
    /// Path to the Python 3 interpreter that runs the MCP server.
    /// Must have `mcp`, `pyserial`, and `mpremote` installed.
    #[serde(default = "default_python")]
    python_path: String,

    /// Optional serial port to use by default, e.g. `/dev/cu.usbmodem1101`
    /// or `COM3`. If unset, the extension auto-detects a connected board.
    #[serde(default)]
    default_port: Option<String>,

    /// Serial baud rate. Default 115200 matches stock MicroPython.
    #[serde(default = "default_baudrate")]
    baudrate: u32,
}

fn default_python() -> String {
    "python3".to_string()
}

fn default_baudrate() -> u32 {
    115200
}

impl Default for MicroPythonSettings {
    fn default() -> Self {
        Self {
            python_path: default_python(),
            default_port: None,
            baudrate: default_baudrate(),
        }
    }
}

struct MicroPythonExtension;

impl zed::Extension for MicroPythonExtension {
    fn new() -> Self {
        Self
    }

    fn context_server_command(
        &mut self,
        _context_server_id: &ContextServerId,
        project: &Project,
    ) -> Result<Command> {
        let settings = ContextServerSettings::for_project("micropython", project)?;
        let parsed: MicroPythonSettings = match settings.settings {
            Some(v) => serde_json::from_value(v).map_err(|e| e.to_string())?,
            None => MicroPythonSettings::default(),
        };

        let mut env = vec![("MPY_BAUDRATE".into(), parsed.baudrate.to_string())];
        if let Some(port) = parsed.default_port {
            env.push(("MPY_DEFAULT_PORT".into(), port));
        }

        Ok(Command {
            command: parsed.python_path,
            args: vec!["-u".into(), "server/server.py".into()],
            env,
        })
    }

    fn context_server_configuration(
        &mut self,
        _context_server_id: &ContextServerId,
        _project: &Project,
    ) -> Result<Option<ContextServerConfiguration>> {
        let installation_instructions =
            include_str!("../configuration/installation_instructions.md").to_string();
        let default_settings = include_str!("../configuration/default_settings.jsonc").to_string();
        let settings_schema =
            serde_json::to_string(&schemars::schema_for!(MicroPythonSettings))
                .map_err(|e| e.to_string())?;

        Ok(Some(ContextServerConfiguration {
            installation_instructions,
            default_settings,
            settings_schema,
        }))
    }
}

zed::register_extension!(MicroPythonExtension);
