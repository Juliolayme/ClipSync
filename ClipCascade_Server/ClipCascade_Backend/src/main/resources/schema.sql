-- query to create the table users if it doesn't exist (Java: Users.class)
CREATE TABLE IF NOT EXISTS users (
    username VARCHAR(255) PRIMARY KEY, -- Username is primary key(unique and not null)
    password VARCHAR(255) NOT NULL, -- Password cannot be null
    role VARCHAR(255) NOT NULL DEFAULT 'USER', -- Default value for role
    enabled BOOLEAN NOT NULL DEFAULT TRUE -- Default value for enabled
);

-- query to create the table user_info if it doesn't exist (Java: UserInfo.class)
CREATE TABLE IF NOT EXISTS user_info (
    username VARCHAR(255) PRIMARY KEY, -- Username is primary key (unique and not null)
    marked_for_deletion BOOLEAN DEFAULT FALSE, -- Flag indicating if the user is marked for deletion
    first_signup BIGINT, -- Timestamp of the user's first signup
    last_login BIGINT, -- Timestamp of the user's last login
    first_signup_ip VARCHAR(255), -- IP address of the user at the time of first signup
    last_login_ip VARCHAR(255), -- IP address of the user at the time of last login
    failed_login_attempts INT DEFAULT 0, -- Number of failed login attempts
    lockout_time VARCHAR(255), -- Lockout time in string format
    password_changed_at BIGINT, -- Timestamp of when the password was last changed
    email VARCHAR(255), -- User's email address
    otp VARCHAR(255), -- One-time password for authentication
    phone VARCHAR(20), -- User's phone number
    first_name VARCHAR(255), -- User's first name
    last_name VARCHAR(255), -- User's last name
    notes TEXT -- Additional notes about the user
);

-- How much the server has passed on, written by TrafficBudget.class now and then
CREATE TABLE IF NOT EXISTS relay_usage (
    used_by VARCHAR(300) NOT NULL, -- 'account:' or 'visitors:' and the username, or 'everybody'
    counted_in VARCHAR(10) NOT NULL, -- The day (2026-12-29) of an account, or the month (2026-12) of everybody
    used_bytes BIGINT NOT NULL,
    PRIMARY KEY (used_by, counted_in)
);

-- The accounts that have a key of their own, see docs/v1/KEYS.md, section 4 (Java: AccountKeys.class).
-- Nothing in the tables above has changed, so an older server still starts with this database.
CREATE TABLE IF NOT EXISTS account_protection (
    username VARCHAR(255) PRIMARY KEY,
    salt VARCHAR(22) NOT NULL, -- For the password, chosen by the device that set it
    rounds INT NOT NULL,
    verifier VARCHAR(255) NOT NULL, -- The row counts only while this equals users.password
    key_id VARCHAR(11), -- Which key it is. Null until a device has made one for the present password
    box_salt VARCHAR(29), -- For the encryption of the next one here in the database
    wrapped_key VARCHAR(118) -- The box with the key, which only the password opens, encrypted once more
);

-- Files that the server keeps for a while, see docs/v1/HELD.md, section 4 (Java: HeldFiles.class). What is in them lies
-- in CC_HELD_FILES_DIR, under the id.
CREATE TABLE IF NOT EXISTS held_parcels (
    id VARCHAR(22) PRIMARY KEY, -- Chosen by the device that sends
    kind VARCHAR(10) NOT NULL, -- 'device', 'link' or 'inbox'
    username VARCHAR(255) NOT NULL,
    sender VARCHAR(22) NOT NULL, -- The id of the device in /my-devices, or that of the inbox
    receiver VARCHAR(22), -- The id of the device. Null for a link
    note VARCHAR(3867) NOT NULL, -- Sealed for the receiver
    plain_bytes BIGINT NOT NULL,
    received INT NOT NULL, -- How many records are there
    state VARCHAR(10) NOT NULL,
    ends_at BIGINT NOT NULL -- In milliseconds: until when it is kept, or stays in the list once it has ended
);
-- For links. Apart, because a server that kept files without links has made the table already
ALTER TABLE held_parcels ADD COLUMN IF NOT EXISTS seconds INT DEFAULT 0 NOT NULL; -- How long it works
ALTER TABLE held_parcels ADD COLUMN IF NOT EXISTS downloads INT DEFAULT 0 NOT NULL; -- How often. 0: nobody counts
ALTER TABLE held_parcels ADD COLUMN IF NOT EXISTS taken INT DEFAULT 0 NOT NULL; -- How many of these are gone

-- Links with which people without an account can send files to one device, see docs/v1/HELD.md, section 6
CREATE TABLE IF NOT EXISTS held_inboxes (
    id VARCHAR(22) PRIMARY KEY, -- Chosen by the device
    username VARCHAR(255) NOT NULL,
    device VARCHAR(22) NOT NULL, -- Its id in /my-devices
    most_bytes BIGINT NOT NULL, -- For all that comes through it
    came_bytes BIGINT NOT NULL,
    ends_at BIGINT NOT NULL -- In milliseconds
);

-- One row with a random value of this server, for the made-up answers about names that do not exist
CREATE TABLE IF NOT EXISTS server_secret (
    id INT PRIMARY KEY,
    secret VARCHAR(43) NOT NULL
);
