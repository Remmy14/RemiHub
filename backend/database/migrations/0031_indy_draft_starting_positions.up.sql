CREATE TABLE indy_pool_draft_starting_positions (
    pool_id INTEGER NOT NULL,
    car_number TEXT NOT NULL,
    starting_position INTEGER NOT NULL CHECK (starting_position > 0),
    PRIMARY KEY (pool_id, car_number)
);
