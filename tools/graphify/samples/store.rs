pub struct Store {
    rows: Vec<u32>,
}

impl Store {
    pub fn sum(&self) -> u32 {
        add(&self.rows)
    }
}

fn add(rows: &[u32]) -> u32 {
    rows.iter().sum()
}
