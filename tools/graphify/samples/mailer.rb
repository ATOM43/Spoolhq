class Mailer
  def deliver(text)
    puts subject(text)
  end

  def subject(text)
    text.lines.first
  end
end
